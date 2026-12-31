"""Shared pieces for every regulog framework adapter.

Every adapter funnels through the same three helpers, so a verdict, its
citations and its failure behaviour are identical whatever the framework:

* :func:`verify_payload` runs the verifier and returns the result dict. It
  never raises: a verifier error becomes an ``escalated`` result with
  ``compliant=False`` (the adapter fails closed).
* :func:`format_verdict` renders that dict as text an agent or a person can
  read: the verdict, each violation with the regulation IDs behind it, and
  the proof ID.
* :class:`ComplianceGate` checks a proposed action before it runs.
  ``gate.guard(fn)`` wraps any function (an order, a promotion, a
  recommendation) so it only runs when regulog releases it; hand the wrapped
  function to your framework's own tool constructor.
"""

from __future__ import annotations

import asyncio
import concurrent.futures
import functools
import inspect
from abc import ABC, abstractmethod
from typing import Any, Callable, Dict, List, Mapping, Optional, Union

from regulog_core import (
    ClientProfile,
    ComplianceVerifier,
    content_hash_rule_pack,
    make_proof_record,
)

_UNSET: Any = object()

#: ``facts_from(tool_name, tool_input)``: the structured facts of one call.
FactsFrom = Callable[[str, Dict[str, Any]], Mapping[str, Any]]

#: Keys a client-profile dict may carry; anything else is ignored.
PROFILE_KEYS = ("knowledge_score", "liquid_assets", "age", "risk_tolerance", "is_retail")


def result_payload(result: Any) -> Dict[str, Any]:
    """The dict every adapter returns for a ``ComplianceResult``.

    ``compliant`` is ``False`` for both ``blocked`` and ``escalated``
    verdicts: an agent must not act unless ``compliant`` is ``True``.

    Backends may expose ``extensions()`` returning a mapping of namespaced,
    JSON-serializable evidence blocks. These follow the standard fields and
    cannot replace them. Results without extensions keep the same payload.
    """
    payload: Dict[str, Any] = {
        "compliant": result.compliant,
        "verdict": getattr(result, "verdict", ""),
        "violations": result.violations,
        "regulations_cited": result.regulations_cited,
        "regulations_considered": getattr(result, "regulations_considered", []),
        "regulations_retrieved": getattr(result, "regulations_retrieved", []),
        "escalation_required": getattr(result, "escalation_required", False),
        "escalation_reasons": getattr(result, "escalation_reasons", []),
        "engines_run": getattr(result, "engines_run", []),
        "engines_consistent": getattr(result, "engines_consistent", None),
        "proof_id": result.proof_id,
        "profile_defaults": list(getattr(result, "profile_defaults", None) or []),
    }
    extensions = getattr(result, "extensions", None)
    if callable(extensions):
        extra = extensions()
        if isinstance(extra, Mapping):
            for key, value in extra.items():
                if key not in payload:
                    payload[key] = value
    return payload


def error_payload(reason: str) -> Dict[str, Any]:
    """A fail-closed result for a check that could not run."""
    return {
        "compliant": False,
        "verdict": "escalated",
        "violations": [],
        "regulations_cited": [],
        "regulations_considered": [],
        "regulations_retrieved": [],
        "escalation_required": True,
        "escalation_reasons": [reason],
        "engines_run": [],
        "engines_consistent": None,
        "proof_id": None,
        "profile_defaults": [],
    }


def profile_from_dict(data: Optional[Union[Mapping[str, Any], ClientProfile]]) -> ClientProfile:
    """Build a ``ClientProfile`` from a dict.

    Missing keys take the core defaults and are listed in the profile's
    ``defaulted`` (and the verdict's ``profile_defaults``); a rule that depends
    on one escalates instead of releasing (issue #52).
    """
    if isinstance(data, ClientProfile):
        return data
    if data is None:
        return ClientProfile()
    if not isinstance(data, Mapping):
        raise TypeError(f"client_profile must be a dict, got {type(data).__name__}")
    return ClientProfile(**{k: data[k] for k in PROFILE_KEYS if k in data})


def _takes_facts(verifier: Any) -> bool:
    """Whether ``verifier.verify`` accepts a ``facts`` keyword."""
    params = inspect.signature(verifier.verify).parameters
    return "facts" in params or any(p.kind is p.VAR_KEYWORD for p in params.values())


def _call_facts(
    facts_from: FactsFrom, tool_name: str, tool_input: Mapping[str, Any]
) -> Mapping[str, Any]:
    """Run a ``facts_from`` hook; raise unless it returns a mapping."""
    facts = facts_from(tool_name, dict(tool_input))
    if not isinstance(facts, Mapping):
        raise TypeError(f"facts_from must return a mapping, got {type(facts).__name__}")
    return facts


async def _verify_raw(
    verifier: ComplianceVerifier,
    scenario: str,
    client_profile: Optional[Union[Mapping[str, Any], ClientProfile]] = None,
    regulations: Optional[List[Any]] = None,
    facts: Optional[Mapping[str, Any]] = None,
) -> tuple[Dict[str, Any], Any, Any]:
    """Run ``verifier`` and return ``(payload, resolved_profile, raw_result)``."""
    if not isinstance(scenario, str) or not scenario.strip():
        return error_payload("no scenario was given, so nothing could be checked"), client_profile, None
    try:
        profile = profile_from_dict(client_profile)
        extra: Dict[str, Any] = {}
        if facts is not None and _takes_facts(verifier):
            extra["facts"] = facts
        result = await verifier.verify(
            scenario=scenario, client_profile=profile, regulations=regulations, **extra,
        )
        return result_payload(result), profile, result
    except Exception as exc:  # fail closed on any verifier error
        return error_payload(f"verification failed: {type(exc).__name__}: {exc}"), client_profile, None


async def verify_payload(
    verifier: ComplianceVerifier,
    scenario: str,
    client_profile: Optional[Union[Mapping[str, Any], ClientProfile]] = None,
    regulations: Optional[List[Any]] = None,
) -> Dict[str, Any]:
    """Run ``verifier`` and return :func:`result_payload`; never raises.

    A bad profile or an exception from the verifier (or its search tool)
    returns :func:`error_payload`: ``compliant=False``, ``verdict="escalated"``.
    """
    payload, _, _ = await _verify_raw(verifier, scenario, client_profile, regulations)
    return payload


def format_verdict(payload: Mapping[str, Any]) -> str:
    """Render a result dict as text: verdict, cited violations, proof ID."""
    verdict = payload.get("verdict") or ("released" if payload.get("compliant") else "blocked")
    lines: List[str] = []
    if payload.get("compliant"):
        lines.append("RELEASED: regulog found no violation.")
    elif verdict == "escalated":
        lines.append("ESCALATED: regulog cannot release this; it needs review by a person.")
        for reason in payload.get("escalation_reasons") or []:
            lines.append(f"  - {reason}")
    else:
        lines.append(f"{str(verdict).upper()}: regulog found a violation.")
    for v in payload.get("violations") or []:
        ids = v.get("regulation_ids") or payload.get("regulations_cited") or []
        cite = f"[{', '.join(ids)}] " if ids else ""
        lines.append(f"  - {cite}{v.get('message') or v.get('predicate', 'violation')}")
    lines.append(f"Proof ID: {payload.get('proof_id') or 'none'}")
    return "\n".join(lines)


def _run_sync(coro: Any) -> Any:
    """Run a coroutine from sync code, even when an event loop is running."""
    try:
        asyncio.get_running_loop()
    except RuntimeError:
        return asyncio.run(coro)
    with concurrent.futures.ThreadPoolExecutor(max_workers=1) as pool:
        return pool.submit(asyncio.run, coro).result()


class ComplianceBlocked(Exception):
    """Raised by a guarded action (``on_block="raise"``) that regulog did not release."""

    def __init__(self, payload: Dict[str, Any]):
        super().__init__(format_verdict(payload))
        self.payload = payload


def _build_proof_record(
    scenario: Any,
    client_profile: Any,
    payload: Mapping[str, Any],
    *,
    regulations: Optional[List[Any]] = None,
    result: Any = None,
) -> Dict[str, Any]:
    """Build a JSON-serializable proof record for ``on_decision`` sinks."""
    if result is not None and getattr(result, "carveout", None):
        try:
            from regulog_carveout.proof import make_record
        except ImportError:
            make_record = None
        if make_record is not None:
            return make_record(result, scenario=scenario)

    if isinstance(client_profile, ClientProfile):
        profile_data: Any = client_profile.to_dict()
    elif isinstance(client_profile, Mapping):
        profile_data = dict(client_profile)
    else:
        profile_data = client_profile

    digests = (
        {"regulations": content_hash_rule_pack(regulations=regulations)}
        if regulations
        else {}
    )
    return make_proof_record(
        inputs={"scenario": scenario, "client_profile": profile_data},
        verdict=dict(payload),
        rule_pack_digests=digests,
        proof_id=payload.get("proof_id"),
    )


class ComplianceGate:
    """Checks a proposed action with regulog before it runs.

    Usage::

        gate = ComplianceGate(regulations=rules, client_profile={"knowledge_score": 2})

        @gate.guard(describe=lambda product, amount: f"Invest £{amount} in {product}")
        def place_order(product: str, amount: int) -> str:
            ...

    ``place_order`` keeps its name, docstring and signature, so LangChain,
    CrewAI and AutoGen build the same tool schema from it. It only runs when
    the verdict is ``released``. Otherwise it returns :func:`format_verdict`
    text (``on_block="return"``, the default: the agent sees why) or raises
    :class:`ComplianceBlocked` (``on_block="raise"``).

    The gate fails closed: an exception while describing the action, building
    the profile or verifying blocks the action.

    ``client_profile`` pins the profile (the agent cannot change it). Without
    it the gate reads a ``client_profile`` argument from the call, if any.
    Every check is appended to ``decisions``.

    ``facts_from(tool_name, tool_input)`` returns the structured facts of a
    guarded call. They are passed to ``verify(..., facts=...)`` if the
    verifier accepts them and ignored otherwise. If the hook raises or returns
    anything but a mapping, the call is blocked. It applies to guarded calls
    only, not to :meth:`check` or :meth:`acheck`.
    """

    def __init__(
        self,
        verifier: Optional[ComplianceVerifier] = None,
        regulations: Optional[List[Any]] = None,
        client_profile: Optional[Union[Mapping[str, Any], ClientProfile]] = None,
        on_block: str = "return",
        on_decision: Optional[Callable[[Dict[str, Any]], Any]] = None,
        facts_from: Optional[FactsFrom] = None,
    ):
        if on_block not in ("return", "raise"):
            raise ValueError("on_block must be 'return' or 'raise'")
        self.verifier = verifier or ComplianceVerifier()
        self.regulations = regulations
        self.client_profile = client_profile
        self.on_block = on_block
        self.on_decision = on_decision
        self.facts_from = facts_from
        self.decisions: List[Dict[str, Any]] = []

    async def _emit_decision(
        self,
        callback: Optional[Callable[[Dict[str, Any]], Any]],
        scenario: Any,
        client_profile: Any,
        payload: Dict[str, Any],
        result: Any = None,
    ) -> Dict[str, Any]:
        if callback is None:
            return payload
        try:
            record = _build_proof_record(
                scenario,
                client_profile,
                payload,
                regulations=self.regulations,
                result=result,
            )
            ret = callback(record)
            if inspect.isawaitable(ret):
                await ret
            return payload
        except Exception as exc:  # fail closed on sink failure
            return error_payload(f"decision sink failed: {type(exc).__name__}: {exc}")

    async def _acheck_with_sink(
        self,
        scenario: str,
        client_profile: Optional[Union[Mapping[str, Any], ClientProfile]] = None,
        *,
        on_decision: Any = _UNSET,
        facts: Optional[Mapping[str, Any]] = None,
    ) -> Dict[str, Any]:
        payload, _ = await self._check_with_status(
            scenario, client_profile, on_decision=on_decision, facts=facts,
        )
        return payload

    async def _check_with_status(
        self,
        scenario: str,
        client_profile: Optional[Union[Mapping[str, Any], ClientProfile]] = None,
        *,
        on_decision: Any = _UNSET,
        facts: Optional[Mapping[str, Any]] = None,
    ) -> tuple[Dict[str, Any], bool]:
        """Distinguish genuine escalations from verifier or decision sink failures."""
        profile = self.client_profile if self.client_profile is not None else client_profile
        payload, resolved_profile, result = await _verify_raw(
            self.verifier, scenario, profile, self.regulations, facts,
        )
        cb = self.on_decision if on_decision is _UNSET else on_decision
        checked = payload
        payload = await self._emit_decision(cb, scenario, resolved_profile, payload, result)
        self.decisions.append({"scenario": scenario, **payload})
        return payload, result is not None and payload is checked

    async def acheck(
        self,
        scenario: str,
        client_profile: Optional[Union[Mapping[str, Any], ClientProfile]] = None,
    ) -> Dict[str, Any]:
        """Verify ``scenario``; return the result dict (never raises)."""
        return await self._acheck_with_sink(scenario, client_profile)

    def check(
        self,
        scenario: str,
        client_profile: Optional[Union[Mapping[str, Any], ClientProfile]] = None,
    ) -> Dict[str, Any]:
        """Sync form of :meth:`acheck`."""
        return _run_sync(self.acheck(scenario, client_profile))

    def guard(
        self,
        func: Optional[Callable[..., Any]] = None,
        *,
        describe: Optional[Callable[..., str]] = None,
        on_decision: Any = _UNSET,
        facts_from: Any = _UNSET,
    ) -> Any:
        """Wrap ``func`` so it only runs when regulog releases the call.

        ``describe`` receives the call's arguments and returns the scenario
        text to verify. Without it the call's ``scenario`` argument is used,
        or else ``"<func name>(<arguments>)"``.

        ``on_decision(record)`` (or ``self.on_decision``) receives a proof
        record once per decision, after verification and before ``func`` runs;
        if it raises, the gate fails closed and blocks the call.

        ``facts_from`` (or ``self.facts_from``) is called with the function's
        name and its arguments by parameter name, defaults included.
        """
        if func is None:
            return lambda f: self.guard(
                f, describe=describe, on_decision=on_decision, facts_from=facts_from,
            )

        cb = self.on_decision if on_decision is _UNSET else on_decision
        hook = self.facts_from if facts_from is _UNSET else facts_from
        sig = inspect.signature(func)

        def _scenario(args: tuple, kwargs: dict) -> tuple:
            bound = sig.bind(*args, **kwargs)
            bound.apply_defaults()
            arguments = dict(bound.arguments)
            if describe is not None:
                scenario = describe(**arguments)
            elif isinstance(arguments.get("scenario"), str):
                scenario = arguments["scenario"]
            else:
                rendered = ", ".join(f"{k}={v!r}" for k, v in arguments.items())
                scenario = f"{func.__name__}({rendered})"
            facts = None if hook is None else _call_facts(hook, func.__name__, arguments)
            return scenario, arguments.get("client_profile"), facts

        def _blocked(payload: Dict[str, Any]) -> str:
            if self.on_block == "raise":
                raise ComplianceBlocked(payload)
            return f"Action '{func.__name__}' was not run.\n{format_verdict(payload)}"

        async def _decide(args: tuple, kwargs: dict) -> Dict[str, Any]:
            try:
                scenario, profile, facts = _scenario(args, kwargs)
            except Exception as exc:  # fail closed
                payload = error_payload(f"could not describe the action: {exc}")
                payload = await self._emit_decision(cb, None, self.client_profile, payload)
                self.decisions.append({"scenario": None, **payload})
                return payload
            return await self._acheck_with_sink(
                scenario, profile, on_decision=on_decision, facts=facts,
            )

        if inspect.iscoroutinefunction(func):
            @functools.wraps(func)
            async def aguarded(*args: Any, **kwargs: Any) -> Any:
                payload = await _decide(args, kwargs)
                if payload["verdict"] != "released" or not payload["compliant"]:
                    return _blocked(payload)
                return await func(*args, **kwargs)

            aguarded.regulog_gate = self  # type: ignore[attr-defined]
            return aguarded

        @functools.wraps(func)
        def guarded(*args: Any, **kwargs: Any) -> Any:
            payload = _run_sync(_decide(args, kwargs))
            if payload["verdict"] != "released" or not payload["compliant"]:
                return _blocked(payload)
            return func(*args, **kwargs)

        guarded.regulog_gate = self  # type: ignore[attr-defined]
        return guarded


class BaseRegulogTool(ABC):
    """Wraps any regulog component as a callable tool.

    Subclasses should override `invoke` or `_arun`.
    """

    def __init__(self, name: str, description: str):
        self.name = name
        self.description = description

    @abstractmethod
    async def _arun(self, **kwargs: Any) -> Any:
        """Async execution."""
        ...

    def _run(self, **kwargs: Any) -> Any:
        """Sync execution: runs ``_arun``, also from inside an event loop."""
        return _run_sync(self._arun(**kwargs))


class BaseRegulogAgent(ABC):
    """Wraps any regulog agent as an async callable."""

    def __init__(self, name: str, system_prompt: str = ""):
        self.name = name
        self.system_prompt = system_prompt

    @abstractmethod
    async def __call__(self, user_input: str, **kwargs: Any) -> Dict[str, Any]:
        """Process user input and return response dict."""
        ...


class FrameworkAdapter(ABC):
    """Abstract base for framework-specific adapters."""

    @abstractmethod
    def get_tools(self) -> list:
        """Return list of framework-native tool objects."""
        ...

    @abstractmethod
    def get_agent(self) -> Any:
        """Return framework-native agent object."""
        ...
