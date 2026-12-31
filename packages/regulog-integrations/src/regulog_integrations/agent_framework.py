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
    from opentelemetry import trace as _otel_trace

    _OTEL_AVAILABLE = True
except ImportError:  # pragma: no cover - otel ships with the agent-framework extra
    _otel_trace = None
    _OTEL_AVAILABLE = False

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

# Name of the exact digest recipe behind `arguments_sha256`: SHA-256 over the
# UTF-8 bytes of the argument JSON with sorted keys, compact separators and
# non-ASCII characters kept as UTF-8. Any change to those bytes gets a new name.
CANONICAL_ARGUMENTS_FORM = "sha256/json-sorted-compact-utf8/v1"


def canonical_arguments(value: Any) -> str:
    """Serialize arguments in the form named by ``CANONICAL_ARGUMENTS_FORM``."""
    return json.dumps(value, sort_keys=True, separators=(",", ":"), ensure_ascii=False)


def _current_trace_id() -> str | None:
    """Return the active W3C trace id as hex, or ``None`` when there is none."""
    if not _OTEL_AVAILABLE:
        return None
    try:
        context = _otel_trace.get_current_span().get_span_context()
    except Exception:
        return None
    trace_id = getattr(context, "trace_id", 0)
    if not trace_id:
        return None
    return format(trace_id, "032x")


def _session_id(session: Any) -> str | None:
    return getattr(session, "session_id", None) if session is not None else None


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
            self.gate.decisions[-1]["approval"] = {
                "approved": approval.approved,
                "request_id": approval.id,
                # request_id + call_id identify the decision; the framework
                # carries call_id in the invocation metadata. Ids may be
                # reused across runs, so the session and trace ids travel
                # with them. Unknown ids stay None, never invented.
                "call_id": context.metadata.get("call_id"),
                "session_id": _session_id(getattr(context, "session", None)),
                "trace_id": _current_trace_id(),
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
                arguments = canonical_arguments(call.parse_arguments() or {})
                record = make_proof_record(
                    inputs={
                        "tool": call.name,
                        "arguments_sha256": hashlib.sha256(arguments.encode("utf-8")).hexdigest(),
                        "arguments_canonical_form": CANONICAL_ARGUMENTS_FORM,
                        "request_id": response.id,
                        # request_id + call_id identify the decision; the proof
                        # id identifies one record of it. Call ids are reused
                        # across runs, so the session and trace ids join an
                        # approval to the right call. Unknown ids stay None.
                        "call_id": getattr(call, "call_id", None),
                        "session_id": _session_id(getattr(context, "session", None)),
                        "trace_id": _current_trace_id(),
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
    "CANONICAL_ARGUMENTS_FORM",
    "RegulogFunctionMiddleware",
    "RegulogApprovalAudit",
    "canonical_arguments",
    "regulog_middleware",
]
