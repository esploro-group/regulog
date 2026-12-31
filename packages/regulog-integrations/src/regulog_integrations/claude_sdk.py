"""Claude Agent SDK integration for regulog.

Two pieces, both built on the SDK's own APIs:

* :class:`RegulogMcpServer` exposes regulog's tools to Claude as an
  in-process SDK MCP server (``claude_agent_sdk.create_sdk_mcp_server``).
  Its tools are named ``mcp__regulog__<tool>`` inside a session.
* :class:`RegulogToolGuard` is a ``PreToolUse`` hook. Before a matching tool
  runs it verifies the call with regulog and denies it, citing the rule and
  the proof ID, unless the verdict is ``released``. Errors deny (fail closed).

From the regulog checkout root: ``uv sync --frozen --package regulog-integrations --extra claude`` (Python 3.10+).
The plain async callables from :meth:`RegulogMcpServer.get_tools` work without
the SDK.
"""

import json
from typing import Any, Callable, Dict, List, Mapping, Optional

from regulog_core import ComplianceVerifier
from regulog_integrations._search import SearchTool, default_search_tool

from regulog_integrations.base import (
    _UNSET,
    ComplianceGate,
    FactsFrom,
    _call_facts,
    format_verdict,
    verify_payload,
)

try:
    from claude_agent_sdk import HookMatcher, create_sdk_mcp_server
    from claude_agent_sdk import tool as sdk_tool
    from regulog_integrations.agent_sdk_config import RegulogAgentOptions
    CLAUDE_SDK_AVAILABLE = True
except ImportError:
    CLAUDE_SDK_AVAILABLE = False
    HookMatcher = None
    create_sdk_mcp_server = None
    sdk_tool = None
    RegulogAgentOptions = None

_INSTALL_HINT = (
    "claude-agent-sdk is not installed. From the regulog checkout root, run: "
    "uv sync --frozen --package regulog-integrations --extra claude"
)

_PROFILE_SCHEMA = {
    "type": "object",
    "description": (
        "Client facts: knowledge_score (1-5), liquid_assets, age, "
        "risk_tolerance (low/medium/high), is_retail (bool)."
    ),
}

_SCHEMAS: Dict[str, Dict[str, Any]] = {
    "regulation_search": {
        "type": "object",
        "properties": {"query": {"type": "string"}, "top_k": {"type": "integer"}},
        "required": ["query"],
    },
    "compliance_verify": {
        "type": "object",
        "properties": {"scenario": {"type": "string"}, "client_profile": _PROFILE_SCHEMA},
        "required": ["scenario"],
    },
    "grounded_response": {
        "type": "object",
        "properties": {"compliance_result": {"type": "object"}},
        "required": ["compliance_result"],
    },
}


def regulog_tool(func: Callable) -> Callable:
    """Mark a function as a regulog tool (sets ``_is_regulog_tool``)."""
    func._is_regulog_tool = True  # type: ignore
    return func


class RegulogMcpServer:
    """regulog's tools, as plain async callables and as an SDK MCP server.

    ``get_tools()`` returns the callables. ``sdk_server()`` returns the
    ``McpSdkServerConfig`` to put in ``ClaudeAgentOptions.mcp_servers``, and
    ``allowed_tools()`` the tool names to allow in a session.
    """

    def __init__(
        self,
        search_tool: Optional[SearchTool] = None,
        verifier: Optional[ComplianceVerifier] = None,
        regulations: Optional[List[Any]] = None,
        client_profile: Optional[Mapping[str, Any]] = None,
        name: str = "regulog",
    ):
        self.name = name
        self.search_tool = search_tool or default_search_tool("claude")
        # Without regulations a verifier has nothing to check, so the default
        # one retrieves from the same search tool (and fails closed on a miss).
        self.verifier = verifier or ComplianceVerifier(search_tool=self.search_tool)
        self.regulations = regulations
        self.client_profile = client_profile
        self._tools: Dict[str, Callable] = {}
        self._register_tools()

    def _register_tools(self) -> None:
        """Register regulog tools as async callables."""

        @regulog_tool
        async def regulation_search(query: str, top_k: int = 5) -> List[Dict[str, Any]]:
            """Search for relevant financial regulations."""
            results = await self.search_tool.search(query, top_k=top_k)
            return [
                {"id": r.id, "title": r.title, "text": r.text, "authority": r.authority}
                for r in results
            ]

        @regulog_tool
        async def compliance_verify(
            scenario: str, client_profile: Optional[Dict[str, Any]] = None,
        ) -> Dict[str, Any]:
            """Verify a proposed investment action. Act only if 'compliant' is true."""
            profile = self.client_profile if self.client_profile is not None else client_profile
            return await verify_payload(self.verifier, scenario, profile, self.regulations)

        @regulog_tool
        async def grounded_response(compliance_result: Dict[str, Any]) -> str:
            """Render a compliance result as text citing regulation IDs and the proof ID."""
            return format_verdict(compliance_result)

        self._tools = {
            "regulation_search": regulation_search,
            "compliance_verify": compliance_verify,
            "grounded_response": grounded_response,
        }

    def get_tools(self) -> Dict[str, Callable]:
        """Return registered tool callables."""
        return self._tools.copy()

    def sdk_tools(self) -> List[Any]:
        """The tools as ``claude_agent_sdk.SdkMcpTool`` objects."""
        if not CLAUDE_SDK_AVAILABLE:
            raise ImportError(_INSTALL_HINT)
        out = []
        for tool_name, fn in self._tools.items():

            async def handler(args: Dict[str, Any], _fn: Callable = fn) -> Dict[str, Any]:
                try:
                    result = await _fn(**args)
                except Exception as exc:
                    return {
                        "content": [{"type": "text", "text": f"regulog error: {exc}"}],
                        "is_error": True,
                    }
                text = result if isinstance(result, str) else json.dumps(result, default=str)
                return {"content": [{"type": "text", "text": text}]}

            out.append(sdk_tool(tool_name, fn.__doc__ or tool_name, _SCHEMAS[tool_name])(handler))
        return out

    def sdk_server(self) -> Any:
        """An in-process MCP server for ``ClaudeAgentOptions(mcp_servers={name: ...})``."""
        if not CLAUDE_SDK_AVAILABLE:
            raise ImportError(_INSTALL_HINT)
        return create_sdk_mcp_server(name=self.name, tools=self.sdk_tools())

    def allowed_tools(self) -> List[str]:
        """Session tool names, e.g. ``mcp__regulog__compliance_verify``."""
        return [f"mcp__{self.name}__{t}" for t in self._tools]


class RegulogToolGuard:
    """A Claude Agent SDK ``PreToolUse`` hook that gates tool calls with regulog.

    ``matcher`` selects the guarded tools (SDK matcher syntax, for example
    ``"mcp__broker__place_order"`` or ``"Bash|Write"``). ``describe(tool_name,
    tool_input)`` returns the scenario to verify; by default it is the input's
    ``scenario`` field, or the tool name and JSON input. The client profile is
    the gate's pinned profile, else the input's ``client_profile``.
    ``facts_from(tool_name, tool_input)`` returns the call's structured facts
    for verifiers that accept them; without it the gate's ``facts_from`` is
    used, if it has one.

    The hook denies the call (``permissionDecision: "deny"``) with the regulog
    verdict text, which cites the regulation IDs and the proof ID, unless the
    verdict is ``released``. An exception in ``describe``, ``facts_from`` or the
    verifier denies the call, as does a ``facts_from`` result that is not a
    mapping. A released call gets no permission decision, so the
    session's normal permission rules still apply; the proof ID is passed back
    as ``additionalContext``.
    """

    def __init__(
        self,
        gate: Optional[ComplianceGate] = None,
        matcher: Optional[str] = None,
        describe: Optional[Callable[[str, Dict[str, Any]], str]] = None,
        on_decision: Any = _UNSET,
        facts_from: Optional[FactsFrom] = None,
    ):
        self.gate = gate or ComplianceGate()
        self.matcher = matcher
        self.describe = describe
        self.on_decision = on_decision
        self.facts_from = facts_from

    def _scenario(self, tool_name: str, tool_input: Dict[str, Any]) -> str:
        if self.describe is not None:
            return self.describe(tool_name, tool_input)
        if isinstance(tool_input.get("scenario"), str):
            return tool_input["scenario"]
        return f"{tool_name}({json.dumps(tool_input, sort_keys=True, default=str)})"

    async def __call__(
        self, input_data: Dict[str, Any], tool_use_id: Optional[str], context: Any,
    ) -> Dict[str, Any]:
        if input_data.get("hook_event_name") not in (None, "PreToolUse"):
            return {}
        tool_name = str(input_data.get("tool_name", ""))
        tool_input = input_data.get("tool_input") or {}
        try:
            scenario = self._scenario(tool_name, tool_input)
            profile = tool_input.get("client_profile") if isinstance(tool_input, dict) else None
            hook = self.facts_from or self.gate.facts_from
            facts = None if hook is None else _call_facts(hook, tool_name, tool_input)
            payload = await self.gate._acheck_with_sink(
                scenario, profile, on_decision=self.on_decision, facts=facts,
            )
        except Exception as exc:  # fail closed
            payload = {"compliant": False, "verdict": "escalated", "violations": [],
                       "escalation_reasons": [f"regulog guard error: {exc}"], "proof_id": None}
            cb = self.gate.on_decision if self.on_decision is _UNSET else self.on_decision
            await self.gate._emit_decision(cb, None, None, payload)
        if payload.get("compliant") and payload.get("verdict") == "released":
            return {"hookSpecificOutput": {
                "hookEventName": "PreToolUse",
                "additionalContext": f"regulog released {tool_name}. Proof ID: {payload['proof_id']}",
            }}
        return {"hookSpecificOutput": {
            "hookEventName": "PreToolUse",
            "permissionDecision": "deny",
            "permissionDecisionReason": format_verdict(payload),
        }}

    def hook_matcher(self) -> Any:
        """A ``HookMatcher`` for ``ClaudeAgentOptions(hooks={"PreToolUse": [...]})``."""
        if not CLAUDE_SDK_AVAILABLE:
            raise ImportError(_INSTALL_HINT)
        return HookMatcher(matcher=self.matcher, hooks=[self])

    def hooks(self) -> Dict[str, List[Any]]:
        """The ``hooks`` mapping for ``ClaudeAgentOptions``."""
        return {"PreToolUse": [self.hook_matcher()]}


__all__ = [
    "ComplianceGate",
    "RegulogAgentOptions",
    "RegulogMcpServer",
    "RegulogToolGuard",
    "regulog_tool",
]
