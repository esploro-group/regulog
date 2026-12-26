"""Gate Microsoft Agent Framework tools and record human approval responses."""

from __future__ import annotations

import hashlib
import json
from pathlib import Path
from typing import Any, Awaitable, Callable, Collection

from pydantic import BaseModel

from regulog_core.provenance import make_proof_record, write_proof
from regulog_integrations.base import ComplianceGate, error_payload, format_verdict

try:
    from agent_framework import (
        AgentContext,
        AgentMiddleware,
        FunctionInvocationContext,
        FunctionMiddleware,
        MiddlewareTermination,
    )

    AGENT_FRAMEWORK_AVAILABLE = True
except ImportError:
    AgentMiddleware = FunctionMiddleware = object
    AGENT_FRAMEWORK_AVAILABLE = False

_INSTALL_HINT = (
    "Microsoft Agent Framework requires Python 3.11+ and the agent-framework extra. "
    "From the regulog checkout root, run: "
    "uv sync --frozen --package regulog-integrations --extra agent-framework"
)

_Describe = Callable[[str, dict[str, Any]], str]
_CallNext = Callable[[], Awaitable[None]]


class RegulogFunctionMiddleware(FunctionMiddleware):
    """Run guarded functions only after an explicit release from the gate."""

    def __init__(
        self,
        gate: ComplianceGate | None = None,
        describe: _Describe | None = None,
        tools: Collection[str] | None = None,
        on_block: str = "return",
    ) -> None:
        if not AGENT_FRAMEWORK_AVAILABLE:
            raise ImportError(_INSTALL_HINT)
        if on_block not in ("return", "terminate"):
            raise ValueError("on_block must be 'return' or 'terminate'")
        self.gate = gate if gate is not None else ComplianceGate()
        self.describe = describe
        if isinstance(tools, str):
            tools = (tools,)
        self.tools = None if tools is None else frozenset(tools)
        self.on_block = on_block

    def _scenario(self, name: str, args: dict[str, Any]) -> str:
        if self.describe is not None:
            return self.describe(name, args)
        if isinstance(args.get("scenario"), str):
            return args["scenario"]
        return f"{name}({json.dumps(args, sort_keys=True, default=str)})"

    async def process(self, context: FunctionInvocationContext, call_next: _CallNext) -> None:
        name = context.function.name
        if self.tools is not None and name not in self.tools:
            await call_next()
            return

        try:
            raw = context.arguments
            args = raw.model_dump() if isinstance(raw, BaseModel) else dict(raw)
            scenario = self._scenario(name, args)
            payload = await self.gate.acheck(scenario, args.get("client_profile"))
        except Exception as exc:
            # Exception messages can contain the tool input.
            payload = error_payload(f"regulog guard error: {type(exc).__name__}")
            self.gate.decisions.append({"scenario": None, **payload})

        # acheck appends its decision immediately before returning. Attach the
        # human decision before yielding control to any other tool invocation.
        approval = context.metadata.get("approval_response")
        if approval is not None:
            call_id = getattr(getattr(approval, "function_call", None), "call_id", None)
            self.gate.decisions[-1]["approval"] = {
                "approved": approval.approved,
                "request_id": approval.id,
                "call_id": call_id if call_id else None,
            }

        if payload.get("compliant") is True and payload.get("verdict") == "released":
            await call_next()
            return

        context.result = format_verdict(payload)
        if self.on_block == "terminate":
            raise MiddlewareTermination(result=context.result)


class RegulogApprovalAudit(AgentMiddleware):
    """Record each approval request ID once, including calls rejected before dispatch."""

    def __init__(self, proof_dir: Path | str | None = None) -> None:
        if not AGENT_FRAMEWORK_AVAILABLE:
            raise ImportError(_INSTALL_HINT)
        self.proof_dir = proof_dir
        self.records: list[dict[str, Any]] = []
        self._seen: set[str] = set()

    async def process(self, context: AgentContext, call_next: _CallNext) -> None:
        for message in context.messages:
            for response in message.contents:
                if response.type != "function_approval_response" or response.id in self._seen:
                    continue
                call = response.function_call
                arguments = json.dumps(
                    call.parse_arguments() or {},
                    sort_keys=True,
                    separators=(",", ":"),
                    ensure_ascii=False,
                )
                call_id = getattr(call, "call_id", None)
                record = make_proof_record(
                    inputs={
                        "tool": call.name,
                        "call_id": call_id if call_id else None,
                        "arguments_sha256": hashlib.sha256(arguments.encode("utf-8")).hexdigest(),
                        "arguments_canonical_form": "json-sorted-compact-utf8",
                        "request_id": response.id,
                    },
                    verdict={"kind": "tool_approval", "approved": response.approved},
                    rule_pack_digests={},
                )
                if self.proof_dir is not None:
                    write_proof(record, self.proof_dir)
                self.records.append(record)
                self._seen.add(response.id)
        await call_next()


def regulog_middleware(
    gate: ComplianceGate | None = None,
    describe: _Describe | None = None,
    proof_dir: Path | str | None = None,
) -> list:
    """Return both middleware instances for Agent(..., middleware=...)."""
    return [RegulogFunctionMiddleware(gate, describe), RegulogApprovalAudit(proof_dir)]


__all__ = [
    "AGENT_FRAMEWORK_AVAILABLE",
    "RegulogFunctionMiddleware",
    "RegulogApprovalAudit",
    "regulog_middleware",
]
