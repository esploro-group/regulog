"""Strands Agents integration for regulog.

Provides :class:`RegulogIntervention`, a ``strands.interventions.InterventionHandler``
that checks every matching tool call with regulog before it runs:

* ``released`` -> ``Proceed(reason="regulog proof <id>")``
* ``escalated`` with ``on_escalated="confirm"`` -> ``Confirm(prompt=...)``
* ``blocked`` / anything else / verifier error -> ``Deny(reason=...)`` (fail closed)

From the regulog checkout root:
``uv sync --frozen --package regulog-integrations --extra strands`` (Python 3.10+).
"""

from __future__ import annotations

import json
from collections.abc import Collection, Mapping
from typing import Any, Callable, Dict, Literal, Optional

from regulog_integrations.base import _UNSET, ComplianceGate, format_verdict

try:
    from strands.interventions import InterventionHandler as _InterventionBase
    from strands.interventions.actions import Confirm, Deny, Proceed

    STRANDS_AVAILABLE = True
except ImportError:
    STRANDS_AVAILABLE = False
    _InterventionBase = object  # type: ignore[assignment,misc]
    Confirm = None  # type: ignore[assignment,misc]
    Deny = None  # type: ignore[assignment,misc]
    Proceed = None  # type: ignore[assignment,misc]

_INSTALL_HINT = (
    "strands-agents is not installed. From the regulog checkout root, run: "
    "uv sync --frozen --package regulog-integrations --extra strands"
)


class RegulogIntervention(_InterventionBase):
    """Strands ``InterventionHandler`` that gates tool calls with regulog."""

    name = "regulog"
    on_error = "deny"

    def __init__(
        self,
        gate: Optional[ComplianceGate] = None,
        tools: Optional[Collection[str]] = None,
        describe: Optional[Callable[[str, Dict[str, Any]], str]] = None,
        on_escalated: Literal["deny", "confirm"] = "deny",
        on_decision: Any = _UNSET,
    ) -> None:
        if not STRANDS_AVAILABLE:
            raise ImportError(_INSTALL_HINT)
        if on_escalated not in ("deny", "confirm"):
            raise ValueError(f"on_escalated must be 'deny' or 'confirm', got {on_escalated!r}")
        self.gate = gate or ComplianceGate()
        if tools is None:
            self.tools: Optional[set[str]] = None
        elif isinstance(tools, str):
            self.tools = {tools}
        else:
            self.tools = set(tools)
        self.describe = describe
        self.on_escalated = on_escalated
        self.on_decision = on_decision

    def _scenario(self, tool_name: str, tool_input: Dict[str, Any]) -> str:
        if self.describe is not None:
            return self.describe(tool_name, tool_input)
        if isinstance(tool_input.get("scenario"), str):
            return tool_input["scenario"]
        return f"{tool_name}({json.dumps(tool_input, sort_keys=True, default=str)})"

    async def before_tool_call(self, event: Any, **kwargs: Any) -> Any:
        tool_use = getattr(event, "tool_use", None)
        if not isinstance(tool_use, Mapping):
            return Deny(reason="regulog guard error: missing tool_use payload")

        tool_name = str(tool_use.get("name", ""))
        if self.tools is not None and tool_name not in self.tools:
            return Proceed()

        raw_input = tool_use.get("input")
        tool_input: Dict[str, Any] = dict(raw_input) if isinstance(raw_input, Mapping) else {}
        try:
            scenario = self._scenario(tool_name, tool_input)
            profile = (
                tool_input.get("client_profile") if isinstance(tool_input, Mapping) else None
            )
            payload = await self.gate._acheck_with_sink(
                scenario,
                profile,
                on_decision=self.on_decision,
            )
        except Exception as exc:  # fail closed
            payload = {
                "compliant": False,
                "verdict": "escalated",
                "violations": [],
                "escalation_reasons": [f"regulog guard error: {exc}"],
                "proof_id": None,
            }
            cb = self.gate.on_decision if self.on_decision is _UNSET else self.on_decision
            await self.gate._emit_decision(cb, None, None, payload)
            return Deny(reason=format_verdict(payload))

        verdict = payload.get("verdict")
        if payload.get("compliant") and verdict == "released":
            return Proceed(reason=f"regulog proof {payload.get('proof_id')}")
        if verdict == "escalated" and self.on_escalated == "confirm":
            return Confirm(prompt=format_verdict(payload))
        return Deny(reason=format_verdict(payload))


__all__ = ["ComplianceGate", "RegulogIntervention", "STRANDS_AVAILABLE"]
