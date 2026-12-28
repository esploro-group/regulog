"""Google Agent Development Kit (ADK) integration for regulog.

:class:`RegulogAdkPlugin` checks each tool call with regulog before ADK runs it.
"""

from __future__ import annotations

import json
from typing import Any, Callable, Collection, Dict, List, Mapping, Optional, Union

from regulog_core import ClientProfile, ComplianceVerifier
from regulog_integrations.base import ComplianceGate, error_payload, format_verdict

try:
    from google.adk.plugins.base_plugin import BasePlugin

    ADK_AVAILABLE = True
except ImportError:
    BasePlugin = object
    ADK_AVAILABLE = False

_INSTALL_HINT = (
    "Google ADK requires Python 3.11+ and the adk extra. "
    "From the regulog checkout root, run: "
    "uv sync --frozen --package regulog-integrations --extra adk"
)


class RegulogAdkPlugin(BasePlugin):
    """Runs a tool only when regulog releases the call.

    Usage::

        plugin = RegulogAdkPlugin(gate, describe=lambda name, args: ...)
        app = App(name="adviser", root_agent=agent, plugins=[plugin, ...])

    **Register regulog first.** ADK stops at the first plugin whose
    ``before_tool_callback`` returns a value, so a plugin placed ahead of this
    one can answer a call without regulog checking it. Plugins and agent
    callbacks that run after it must not change the tool arguments: regulog
    has already checked the originals.

    Pass a ``gate``, or the ``verifier``, ``regulations`` and
    ``client_profile`` to build one from. ``describe(tool_name, args)``
    returns the scenario to verify; by default it is the string ``scenario``
    argument, or else the tool name and its arguments. ``tools`` limits the
    check to those tool names; every other tool runs unchecked. By default
    every tool is checked, including ADK's own ``transfer_to_agent``.

    A call that is not released does not run, and the model receives
    ``{"error": <verdict text>, "regulog": <result dict>}`` in place of the
    tool result. Any exception while checking blocks the call.
    """

    def __init__(
        self,
        gate: Optional[ComplianceGate] = None,
        describe: Optional[Callable[[str, Dict[str, Any]], str]] = None,
        tools: Optional[Collection[str]] = None,
        *,
        verifier: Optional[ComplianceVerifier] = None,
        regulations: Optional[List[Any]] = None,
        client_profile: Optional[Union[Mapping[str, Any], ClientProfile]] = None,
        name: str = "regulog",
    ) -> None:
        if not ADK_AVAILABLE:
            raise ImportError(_INSTALL_HINT)
        if gate is None:
            gate = ComplianceGate(verifier, regulations, client_profile)
        elif any(arg is not None for arg in (verifier, regulations, client_profile)):
            raise ValueError("pass either gate or verifier/regulations/client_profile, not both")
        super().__init__(name=name)
        self.gate = gate
        self.describe = describe
        if isinstance(tools, str):
            tools = (tools,)
        self.tools = None if tools is None else frozenset(tools)

    def _scenario(self, name: str, args: Dict[str, Any]) -> str:
        if self.describe is not None:
            return self.describe(name, args)
        if isinstance(args.get("scenario"), str):
            return args["scenario"]
        return f"{name}({json.dumps(args, sort_keys=True, default=str)})"

    async def before_tool_callback(
        self, *, tool: Any, tool_args: Dict[str, Any], tool_context: Any
    ) -> Optional[Dict[str, Any]]:
        """Return ``None`` to let the call run, or a dict to replace its result."""
        try:
            if self.tools is not None and tool.name not in self.tools:
                return None
            scenario = self._scenario(tool.name, tool_args)
            payload = await self.gate.acheck(scenario, tool_args.get("client_profile"))
            if payload.get("compliant") is True and payload.get("verdict") == "released":
                return None
            return {"error": format_verdict(payload), "regulog": payload}
        except Exception as exc:
            # Exception messages can contain the tool input.
            payload = error_payload(f"regulog guard error: {type(exc).__name__}")
            self.gate.decisions.append({"scenario": None, **payload})
            return {"error": format_verdict(payload), "regulog": payload}


__all__ = ["ADK_AVAILABLE", "RegulogAdkPlugin"]
