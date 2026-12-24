"""PydanticAI integration for regulog.

PydanticAI agents take typed tools and validate their final output. This
adapter exposes regulog in that shape:

* :class:`RegulogComplianceTool` verifies a proposed action and returns the
  shared result dict; ``as_tool()`` returns it as a PydanticAI ``Tool``.
* :class:`RegulogRegulationRetriever` retrieves regulations as a ``Tool``.
* :class:`RegulogOutputGuard` is an output validator
  (``agent.output_validator(...)``): when the agent's output is not released it
  raises ``ModelRetry`` with the verdict, so the model can try again; if
  retries are exhausted the run fails instead of returning the output.
* Action tools are guarded with
  :class:`regulog_integrations.base.ComplianceGate`: ``gate.guard(fn)`` keeps
  the function's typed signature, so PydanticAI builds its schema from it and
  the action only runs when regulog releases the call.

From the regulog checkout root: ``uv sync --frozen --package regulog-integrations --extra pydantic-ai`` (Python 3.10+).
"""

from __future__ import annotations

from typing import Any, Callable, Dict, List, Mapping, Optional

from pydantic import BaseModel

from regulog_core import ComplianceVerifier
from regulog_integrations._search import SearchTool, default_search_tool

from regulog_integrations.base import (
    BaseRegulogTool,
    ComplianceGate,
    error_payload,
    format_verdict,
    verify_payload,
)

try:
    from pydantic_ai import ModelRetry, Tool

    PYDANTIC_AI_AVAILABLE = True
except ImportError:  # pragma: no cover - exercised when the extra is absent
    ModelRetry = None
    Tool = None
    PYDANTIC_AI_AVAILABLE = False

_INSTALL_HINT = (
    "PydanticAI is not installed. From the regulog checkout root, run: "
    "uv sync --frozen --package regulog-integrations --extra pydantic-ai"
)


class RegulogComplianceTool(BaseRegulogTool):
    """PydanticAI tool that verifies a scenario and returns the result dict.

    The model supplies ``scenario`` and ``client_profile``. The rules come
    from the operator: pass ``regulations=`` (a list of ``{id, text}``), or a
    ``verifier`` wired to a search tool. ``client_profile=`` pins the profile
    so the model cannot change it. ``as_tool()`` returns the PydanticAI
    ``Tool`` to put in ``Agent(..., tools=[...])``.
    """

    name = "regulog_compliance"
    description = (
        "Verify whether a proposed investment action is compliant with regulations. "
        "Pass 'scenario' (str) and 'client_profile' (dict with knowledge_score, "
        "liquid_assets, age, risk_tolerance, is_retail). Act only if the result's "
        "'compliant' is true; 'verdict' is released, blocked or escalated, and "
        "'proof_id' identifies the proof."
    )

    def __init__(
        self,
        verifier: Optional[ComplianceVerifier] = None,
        regulations: Optional[List[Any]] = None,
        client_profile: Optional[Mapping[str, Any]] = None,
    ):
        if not PYDANTIC_AI_AVAILABLE:
            raise ImportError(_INSTALL_HINT)
        super().__init__(self.name, self.description)
        self._verifier = verifier or ComplianceVerifier()
        self._regulations = regulations
        self._pinned_profile = client_profile

    async def averify(
        self,
        scenario: str,
        client_profile: Optional[Mapping[str, Any]] = None,
        regulations: Optional[List[Any]] = None,
    ) -> Dict[str, Any]:
        """Verify directly (not through PydanticAI); never raises.

        ``regulations`` overrides the tool's own rule set for this call.
        """
        profile = self._pinned_profile if self._pinned_profile is not None else client_profile
        regs = regulations if regulations is not None else self._regulations
        return await verify_payload(self._verifier, scenario, profile, regs)

    async def _tool(
        self,
        scenario: str,
        client_profile: Optional[Dict[str, Any]] = None,
    ) -> Dict[str, Any]:
        """Verify a proposed action.

        Args:
            scenario: The proposed action or recommendation, in plain words.
            client_profile: Client facts: knowledge_score (1-5), liquid_assets, age,
                risk_tolerance (low/medium/high), is_retail (bool).
        """
        return await self.averify(scenario, client_profile)

    async def _arun(
        self,
        scenario: str,
        client_profile: Optional[Mapping[str, Any]] = None,
        **_: Any,
    ) -> Dict[str, Any]:
        return await self.averify(scenario, client_profile)

    async def __call__(
        self,
        scenario: str,
        client_profile: Optional[Mapping[str, Any]] = None,
    ) -> Dict[str, Any]:
        """Verify ``scenario``; use :meth:`as_tool` to pass the tool to an agent."""
        return await self.averify(scenario, client_profile)

    def as_tool(self) -> Any:
        """Return a PydanticAI ``Tool`` for this verifier."""
        return Tool(self._tool, name=self.name, description=self.description, takes_ctx=False)


class RegulogRegulationRetriever(BaseRegulogTool):
    """PydanticAI tool that retrieves relevant regulations for a query."""

    name = "regulog_regulation_retriever"
    description = (
        "Retrieve relevant financial regulations for a given query. "
        "Pass 'query' (str) and optionally 'top_k' (int, default 5)."
    )

    def __init__(self, search_tool: Optional[SearchTool] = None):
        if not PYDANTIC_AI_AVAILABLE:
            raise ImportError(_INSTALL_HINT)
        super().__init__(self.name, self.description)
        self._search_tool = search_tool or default_search_tool("pydantic-ai")

    async def _arun(
        self,
        query: str,
        top_k: int = 5,
        **_: Any,
    ) -> List[Dict[str, Any]]:
        results = await self._search_tool.search(query, top_k=top_k)
        return [
            {
                "id": r.id,
                "title": r.title,
                "text": r.text,
                "domain": r.domain,
                "rule_type": r.rule_type,
                "authority": r.authority,
                "relevance_score": r.relevance_score,
            }
            for r in results
        ]

    async def _tool(self, query: str, top_k: int = 5) -> List[Dict[str, Any]]:
        """Search financial regulations.

        Args:
            query: What to search the regulations for.
            top_k: How many regulations to return.
        """
        return await self._arun(query, top_k=top_k)

    async def __call__(self, query: str, top_k: int = 5) -> List[Dict[str, Any]]:
        """Retrieve regulations; use :meth:`as_tool` to pass the tool to an agent."""
        return await self._arun(query, top_k=top_k)

    def as_tool(self) -> Any:
        """Return a PydanticAI ``Tool`` for this retriever."""
        return Tool(self._tool, name=self.name, description=self.description, takes_ctx=False)


class RegulogOutputGuard:
    """PydanticAI output validator (guardrail) that checks the final output.

    Register it with ``agent.output_validator(guard)``. The scenario comes from
    ``describe(output)``; without it, a string output is verified as-is, an
    output with a ``scenario`` attribute uses that, and any other value is
    rendered as JSON (Pydantic models) or ``str(output)``.

    When regulog does not release the output the validator raises
    ``ModelRetry`` with :func:`format_verdict` text: the model sees the verdict,
    the rules that fired and the proof ID. If retries are exhausted the run
    fails, so a non-compliant output is never returned. The guard fails closed:
    an error while describing or checking the output also raises ``ModelRetry``.
    Every check is recorded in ``gate.decisions``. The client profile is the
    gate's pinned profile, else a ``client_profile`` on the output (dict or
    attribute) when present.
    """

    def __init__(
        self,
        gate: Optional[ComplianceGate] = None,
        describe: Optional[Callable[[Any], str]] = None,
    ):
        if not PYDANTIC_AI_AVAILABLE:
            raise ImportError(_INSTALL_HINT)
        self.gate = gate or ComplianceGate()
        self.describe = describe

    def _scenario(self, output: Any) -> str:
        if self.describe is not None:
            return self.describe(output)
        if isinstance(output, str):
            return output
        scenario = getattr(output, "scenario", None)
        if isinstance(scenario, str):
            return scenario
        if isinstance(output, BaseModel):
            return output.model_dump_json()
        return str(output)

    @staticmethod
    def _profile(output: Any) -> Any:
        if isinstance(output, dict):
            return output.get("client_profile")
        return getattr(output, "client_profile", None)

    async def __call__(self, output: Any) -> Any:
        """Return ``output`` if released; otherwise raise ``ModelRetry``."""
        try:
            scenario = self._scenario(output)
            payload = await self.gate.acheck(scenario, self._profile(output))
        except Exception as exc:  # fail closed
            payload = error_payload(f"could not check the output: {exc}")
            self.gate.decisions.append({"scenario": None, **payload})
        if payload.get("compliant") is True and payload.get("verdict") == "released":
            return output
        raise ModelRetry(format_verdict(payload))


def compliance_tools(
    search_tool: Optional[SearchTool] = None,
    verifier: Optional[ComplianceVerifier] = None,
    regulations: Optional[List[Any]] = None,
    client_profile: Optional[Mapping[str, Any]] = None,
) -> List[Any]:
    """Return the retrieval and compliance tools as PydanticAI ``Tool`` objects.

    ``regulations`` fixes the rule set for the compliance tool; otherwise the
    verifier (by default wired to ``search_tool``) retrieves rules, and a
    retrieval miss fails closed. ``client_profile`` pins the profile.
    """
    if not PYDANTIC_AI_AVAILABLE:
        raise ImportError(_INSTALL_HINT)
    search = search_tool or getattr(verifier, "search_tool", None) or default_search_tool("pydantic-ai")
    return [
        RegulogRegulationRetriever(search_tool=search).as_tool(),
        RegulogComplianceTool(
            verifier=verifier or ComplianceVerifier(search_tool=search),
            regulations=regulations,
            client_profile=client_profile,
        ).as_tool(),
    ]


__all__ = [
    "RegulogComplianceTool",
    "RegulogRegulationRetriever",
    "RegulogOutputGuard",
    "compliance_tools",
]
