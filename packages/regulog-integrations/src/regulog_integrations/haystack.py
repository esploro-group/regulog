"""Gate Haystack Agent tool calls via its native ConfirmationHook."""

from __future__ import annotations

import json
from typing import Any, Callable, Literal

from regulog_integrations.base import (
    _UNSET,
    ComplianceGate,
    _run_sync,
    error_payload,
    format_verdict,
)

try:
    from haystack import default_from_dict, default_to_dict
    from haystack.hooks.human_in_the_loop import ToolExecutionDecision
    from haystack.hooks.human_in_the_loop.types import ConfirmationStrategy

    HAYSTACK_AVAILABLE = True
except ImportError:
    HAYSTACK_AVAILABLE = False


class RegulogConfirmationStrategy:
    """Only release compliant calls. Optionally route genuine escalations to a reviewer."""

    def __init__(
        self,
        gate: ComplianceGate | None = None,
        describe: Callable[[str, dict[str, Any]], str] | None = None,
        on_escalated: Literal["reject", "delegate"] = "reject",
        on_decision: Any = _UNSET,
        *,
        delegate: ConfirmationStrategy | None = None,
    ) -> None:
        if not HAYSTACK_AVAILABLE:
            raise ImportError(
                "From the regulog checkout root, run: "
                "uv sync --frozen --package regulog-integrations --extra haystack"
            )
        if on_escalated not in ("reject", "delegate"):
            raise ValueError("on_escalated must be 'reject' or 'delegate'")
        if on_escalated == "delegate" and delegate is None:
            raise ValueError("on_escalated='delegate' requires a delegate strategy")
        self._default_gate = gate is None
        self.gate = gate or ComplianceGate()
        self.describe = describe
        self.on_escalated = on_escalated
        self.on_decision = on_decision
        self.delegate = delegate

    async def _check(
        self, tool_name: str, tool_params: dict[str, Any], tool_call_id: str | None
    ) -> ToolExecutionDecision | None:
        try:
            if self.describe is not None:
                scenario = self.describe(tool_name, tool_params)
            elif isinstance(tool_params.get("scenario"), str):
                scenario = tool_params["scenario"]
            else:
                scenario = f"{tool_name}({json.dumps(tool_params, sort_keys=True, default=str)})"
            payload, checked = await self.gate._check_with_status(
                scenario, tool_params.get("client_profile"), on_decision=self.on_decision
            )
        except Exception as exc:
            payload = error_payload(f"regulog guard error: {exc}")
            cb = self.gate.on_decision if self.on_decision is _UNSET else self.on_decision
            payload = await self.gate._emit_decision(cb, None, None, payload)
            checked = False

        verdict = payload.get("verdict")
        if checked and verdict == "escalated" and self.on_escalated == "delegate":
            return None
        execute = checked and verdict == "released" and payload.get("compliant") is True
        return ToolExecutionDecision(
            tool_name=tool_name,
            tool_call_id=tool_call_id,
            execute=execute,
            feedback=format_verdict(payload),
            final_tool_params=tool_params if execute else None,
        )

    def run(self, **kwargs: Any) -> ToolExecutionDecision:
        decision = _run_sync(
            self._check(kwargs["tool_name"], kwargs["tool_params"], kwargs.get("tool_call_id"))
        )
        if decision is not None:
            return decision
        assert self.delegate is not None
        return self.delegate.run(**kwargs)

    async def run_async(self, **kwargs: Any) -> ToolExecutionDecision:
        decision = await self._check(
            kwargs["tool_name"], kwargs["tool_params"], kwargs.get("tool_call_id")
        )
        if decision is not None:
            return decision
        assert self.delegate is not None
        return await self.delegate.run_async(**kwargs)

    def to_dict(self) -> dict[str, Any]:
        """Never silently replace a custom policy with the default gate on reload."""
        if (
            not self._default_gate
            or self.describe is not None
            or self.on_decision is not _UNSET
            or self.delegate is not None
        ):
            raise ValueError("Recreate custom gates, delegates and callbacks at runtime")
        return default_to_dict(self)

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> RegulogConfirmationStrategy:
        return default_from_dict(cls, data)
