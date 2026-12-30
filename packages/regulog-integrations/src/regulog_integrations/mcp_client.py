"""MCP Python SDK v2 client middleware for regulog.

:class:`RegulogMcpClientMiddleware` is a ``Client(middleware=[...])`` entry for
the official ``mcp`` Python SDK v2. It wraps every request the client sends and
checks each ``tools/call`` with regulog before it leaves the process. A call is
handed on only when the verdict is ``released``; otherwise the server never sees
it and the client gets a ``CallToolResult`` with ``isError`` set, citing the
rules that fired and the proof ID.

The SDK marks client middleware as provisional: it may change in a 2.x minor
release. Client middleware was added in ``mcp`` 2.4, which needs Python 3.11+.
This adapter pins the tested range ``mcp>=2.4,<3``.

From the regulog checkout root:
``uv sync --frozen --package regulog-integrations --extra mcp-client``
"""

from __future__ import annotations

import hashlib
import json
from pathlib import Path
from typing import Any, Callable, Collection, Dict, Mapping, Optional, Tuple, Union

from regulog_core import ClientProfile, ComplianceVerifier
from regulog_core.provenance import canonical_json, make_proof_record, write_proof
from regulog_integrations.base import ComplianceGate, error_payload, format_verdict

try:
    from mcp.types import CallToolResult, TextContent
    MCP_CLIENT_AVAILABLE = True
except ImportError:
    MCP_CLIENT_AVAILABLE = False
    CallToolResult = None
    TextContent = None

#: Alias kept for the availability check; either flag being False disables the adapter.
MCP_AVAILABLE = MCP_CLIENT_AVAILABLE

_INSTALL_HINT = (
    "mcp>=2.4 is not installed. From the regulog checkout root, run: "
    "uv sync --frozen --package regulog-integrations --extra mcp-client"
)


def arguments_sha256(arguments: Mapping[str, Any]) -> str:
    """SHA-256 (hex) of the arguments' canonical JSON.

    Uses :func:`regulog_core.provenance.canonical_json` (sorted keys, compact
    separators, ``ensure_ascii=False``) so the hash matches what mpl and regulus
    compute for the same call.
    """
    return hashlib.sha256(canonical_json(arguments).encode("utf-8")).hexdigest()


def _read_call_params(params: Any) -> Tuple[str, Any]:
    """Read ``(name, arguments)`` from a ``tools/call`` params value.

    The SDK may hand over a mapping or a typed params object; both are read here
    so a bad shape raises inside the middleware's fail-closed block. Raises
    ``TypeError`` when there is no tool name.
    """
    data: Any = params
    if not isinstance(params, Mapping):
        dump = getattr(params, "model_dump", None)
        if callable(dump):
            data = dump()
        elif params is not None:
            return _check_name(getattr(params, "name", None)), getattr(params, "arguments", None)
        else:
            data = {}
    if not isinstance(data, Mapping):
        raise TypeError("params must be a mapping or a model")
    return _check_name(data.get("name")), data.get("arguments")


def _check_name(name: Any) -> str:
    if not isinstance(name, str) or not name:
        raise TypeError("tools/call has no tool name")
    return name


class RegulogMcpClientMiddleware:
    """Client middleware that checks each ``tools/call`` with regulog.

    Pass an instance to ``Client(..., middleware=[middleware])``. The SDK calls
    it as ``await middleware(message, call_next)``.

    * A message whose method is not ``tools/call`` passes through untouched.
    * For ``tools/call`` the tool name and arguments become the scenario and are
      checked through the gate. A released call is sent with ``call_next``.
    * A blocked or escalated call never reaches the server: the middleware
      returns a ``CallToolResult`` with ``is_error=True`` and the verdict text
      (rule IDs, citations and proof ID). Escalation says a person has to
      decide.
    * Arguments that are not a JSON object, params that cannot be read, and any
      exception in describing or checking the call all fail closed with the
      same refusal.

    ``describe(tool_name, arguments)`` returns the scenario to verify; without
    it the call's string ``scenario`` argument is used, or else the tool name
    and its JSON arguments (the same default as ``RegulogToolGuard``). The
    client profile is the gate's pinned profile, else the call's
    ``client_profile`` argument. ``tools`` limits the check to the named tools;
    every other tool runs unchecked. By default every tool is checked.

    With ``proof_dir`` set, each checked call writes a proof record via
    ``write_proof``. Its inputs hold the tool name and the SHA-256 of the
    arguments' canonical JSON, never the raw arguments. ``records`` keeps the
    records in memory either way.
    """

    def __init__(
        self,
        gate: Optional[ComplianceGate] = None,
        describe: Optional[Callable[[str, Dict[str, Any]], str]] = None,
        tools: Optional[Collection[str]] = None,
        proof_dir: Optional[Union[str, Path]] = None,
        *,
        verifier: Optional[ComplianceVerifier] = None,
        regulations: Optional[list] = None,
        client_profile: Optional[Union[Mapping[str, Any], ClientProfile]] = None,
    ) -> None:
        if not (MCP_CLIENT_AVAILABLE and MCP_AVAILABLE):
            raise ImportError(_INSTALL_HINT)
        if gate is None:
            gate = ComplianceGate(verifier, regulations, client_profile)
        elif any(arg is not None for arg in (verifier, regulations, client_profile)):
            raise ValueError("pass either gate or verifier/regulations/client_profile, not both")
        self.gate = gate
        self.describe = describe
        if isinstance(tools, str):
            tools = (tools,)
        self.tools = None if tools is None else frozenset(tools)
        self.proof_dir = Path(proof_dir) if proof_dir is not None else None
        self.records: list = []

    def _scenario(self, name: str, args: Dict[str, Any]) -> str:
        if self.describe is not None:
            return self.describe(name, args)
        if isinstance(args.get("scenario"), str):
            return args["scenario"]
        return f"{name}({json.dumps(args, sort_keys=True, default=str)})"

    def _refusal(self, payload: Mapping[str, Any]) -> Any:
        return CallToolResult(
            content=[TextContent(type="text", text=format_verdict(payload))],
            is_error=True,
        )

    def _write_record(
        self, name: str, args: Mapping[str, Any], payload: Dict[str, Any]
    ) -> Dict[str, Any]:
        record = make_proof_record(
            inputs={
                "kind": "regulog.mcp_client/v1",
                "tool": name,
                "arguments_sha256": arguments_sha256(args),
            },
            verdict=payload,
            rule_pack_digests={},
            proof_id=payload.get("proof_id"),
        )
        if self.proof_dir is not None:
            write_proof(record, self.proof_dir)
        self.records.append(record)
        return record

    async def __call__(self, message: Any, call_next: Callable[[Any], Any]) -> Any:
        if getattr(message, "method", None) != "tools/call":
            return await call_next(message)
        name = ""
        args: Dict[str, Any] = {}
        try:
            name, raw_args = _read_call_params(getattr(message, "params", None))
            if self.tools is not None and name not in self.tools:
                return await call_next(message)
            if raw_args is None:
                raw_args = {}
            if not isinstance(raw_args, Mapping):
                raise TypeError("arguments must be a JSON object")
            args = dict(raw_args)
            scenario = self._scenario(name, args)
            payload = await self.gate.acheck(scenario, args.get("client_profile"))
        except Exception as exc:  # fail closed
            # Exception messages can contain the tool input; keep only its type.
            payload = error_payload(f"regulog guard error: {type(exc).__name__}")
            self.gate.decisions.append({"scenario": None, **payload})
        self._write_record(name, args, payload)
        if payload.get("compliant") is True and payload.get("verdict") == "released":
            return await call_next(message)
        return self._refusal(payload)


__all__ = [
    "MCP_AVAILABLE",
    "MCP_CLIENT_AVAILABLE",
    "RegulogMcpClientMiddleware",
    "arguments_sha256",
]
