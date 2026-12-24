"""LangChain integration for regulog.

Wraps regulog components as LangChain ``BaseTool`` subclasses, so they work
with ``langchain.agents.create_agent``, LangGraph's ``ToolNode`` and any
runnable that takes tools. Invoke them the LangChain way:
``await tool.ainvoke({...})`` or ``tool.invoke({...})``.

To guard an action tool (only run it when regulog releases it), wrap the
function with :class:`regulog_integrations.base.ComplianceGate` and pass it to
``langchain_core.tools.tool`` / ``StructuredTool.from_function``. On
LangChain 1.x, :class:`RegulogToolMiddleware` does the same for every tool
call an agent makes: pass it to ``create_agent(..., middleware=[...])`` and a
call regulog does not release never runs.

From the regulog checkout root: ``uv sync --frozen --package regulog-integrations --extra langchain``
"""

import json
from typing import Any, Callable, Collection, Dict, List, Mapping, Optional, Type

from pydantic import BaseModel, Field

from regulog_integrations.base import BaseRegulogTool  # noqa: F401  (re-exported for parity)
from regulog_integrations.base import (
    ComplianceGate,
    _run_sync,
    error_payload,
    format_verdict,
    verify_payload,
)
from regulog_core import ComplianceVerifier, ClientProfile, PythonDatalogBackend, Fact, Rule  # noqa: F401
from regulog_integrations._search import SearchTool, default_search_tool

try:
    from langchain_core.tools import BaseTool
    LANGCHAIN_AVAILABLE = True
except ImportError:
    LANGCHAIN_AVAILABLE = False
    BaseTool = object

try:
    from langchain.agents.middleware import AgentMiddleware
    from langchain_core.messages import ToolMessage

    LANGCHAIN_MIDDLEWARE_AVAILABLE = True
except ImportError:
    LANGCHAIN_MIDDLEWARE_AVAILABLE = False
    AgentMiddleware = object
    ToolMessage = None

_INSTALL_HINT = (
    "LangChain is not installed. From the regulog checkout root, run: "
    "uv sync --frozen --package regulog-integrations --extra langchain"
)
_MIDDLEWARE_INSTALL_HINT = (
    "LangChain middleware needs langchain>=1.0. From the regulog checkout root, run: "
    'uv sync --frozen --package regulog-integrations --extra langchain'
)


class ComplianceInput(BaseModel):
    """Arguments the model passes to ``regulog_compliance``."""

    scenario: str = Field(description="The proposed action or recommendation, in plain words.")
    client_profile: Dict[str, Any] = Field(
        default_factory=dict,
        description=(
            "Client facts: knowledge_score (1-5), liquid_assets, age, "
            "risk_tolerance (low/medium/high), is_retail (bool)."
        ),
    )


class RetrieverInput(BaseModel):
    """Arguments the model passes to ``regulog_regulation_retriever``."""

    query: str = Field(description="What to search the regulations for.")
    top_k: int = Field(default=5, description="How many regulations to return.")


class DatalogInput(BaseModel):
    """Arguments for ``regulog_datalog_executor``."""

    datalog_code: str = Field(description="Datalog rules to run.")
    facts: List[str] = Field(
        default_factory=list,
        description="Ground facts such as 'is_retail(true)'; the trailing period is optional.",
    )


class RegulogComplianceTool(BaseTool if LANGCHAIN_AVAILABLE else object):
    """LangChain tool that verifies a scenario and returns the result dict.

    The model supplies ``scenario`` and ``client_profile``. The rules come from
    the operator: pass ``regulations=`` (a list of ``{id, text}``), or a
    ``verifier`` wired to a search tool. ``client_profile=`` pins the profile
    so the model cannot change it.
    """

    name: str = "regulog_compliance"
    description: str = (
        "Verify whether a proposed investment action is compliant with regulations. "
        "Pass 'scenario' (str) and 'client_profile' (dict with knowledge_score, "
        "liquid_assets, age, risk_tolerance, is_retail). Act only if the result's "
        "'compliant' is true; 'verdict' is released, blocked or escalated, and "
        "'proof_id' identifies the proof."
    )
    args_schema: Type[BaseModel] = ComplianceInput

    def __init__(
        self,
        verifier: Optional[ComplianceVerifier] = None,
        regulations: Optional[List[Any]] = None,
        client_profile: Optional[Mapping[str, Any]] = None,
    ):
        if not LANGCHAIN_AVAILABLE:
            raise ImportError(_INSTALL_HINT)
        super().__init__()
        self._verifier = verifier or ComplianceVerifier()
        self._regulations = regulations
        self._pinned_profile = client_profile

    async def averify(
        self,
        scenario: str,
        client_profile: Optional[Mapping[str, Any]] = None,
        regulations: Optional[List[Any]] = None,
    ) -> Dict[str, Any]:
        """Verify directly (not through LangChain); never raises.

        ``regulations`` overrides the tool's own rule set for this call.
        """
        profile = self._pinned_profile if self._pinned_profile is not None else client_profile
        regs = regulations if regulations is not None else self._regulations
        return await verify_payload(self._verifier, scenario, profile, regs)

    async def _arun(self, scenario: str, client_profile: Optional[Dict[str, Any]] = None,
                    **_: Any) -> Dict[str, Any]:
        return await self.averify(scenario, client_profile)

    def _run(self, scenario: str, client_profile: Optional[Dict[str, Any]] = None,
             **_: Any) -> Dict[str, Any]:
        return _run_sync(self.averify(scenario, client_profile))


class RegulogRegulationRetriever(BaseTool if LANGCHAIN_AVAILABLE else object):
    """LangChain tool that retrieves relevant regulations for a query."""

    name: str = "regulog_regulation_retriever"
    description: str = (
        "Retrieve relevant financial regulations for a given query. "
        "Pass 'query' (str) and optionally 'top_k' (int, default 5)."
    )
    args_schema: Type[BaseModel] = RetrieverInput

    def __init__(self, search_tool: Optional[SearchTool] = None):
        if not LANGCHAIN_AVAILABLE:
            raise ImportError(_INSTALL_HINT)
        super().__init__()
        self._search_tool = search_tool or default_search_tool("langchain")

    async def _arun(self, query: str, top_k: int = 5, **_: Any) -> List[Dict[str, Any]]:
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

    def _run(self, query: str, top_k: int = 5, **_: Any) -> List[Dict[str, Any]]:
        return _run_sync(self._arun(query=query, top_k=top_k))


class RegulogDatalogExecutor(BaseTool if LANGCHAIN_AVAILABLE else object):
    """LangChain tool that executes a Datalog program against facts."""

    name: str = "regulog_datalog_executor"
    description: str = (
        "Execute a Datalog proof program against ground facts. "
        "Pass 'datalog_code' (str) and 'facts' (list of strings like "
        "'client_profile(3, 50000, 35, medium, retail)')."
    )
    args_schema: Type[BaseModel] = DatalogInput

    def __init__(self) -> None:
        if not LANGCHAIN_AVAILABLE:
            raise ImportError(_INSTALL_HINT)
        super().__init__()

    def _run(self, datalog_code: str, facts: Optional[List[str]] = None, **_: Any) -> Dict[str, Any]:
        backend = PythonDatalogBackend()
        for fs in facts or []:
            line = fs.strip()
            if not line.endswith("."):
                line = line + "."
            backend.parse(line)
        backend.parse(datalog_code)
        proof = backend.run()
        return {
            "violations": proof.violations,
            "derived_facts": [str(f) for f in proof.derived_facts],
            "facts": [str(f) for f in proof.facts],
        }

    async def _arun(self, datalog_code: str, facts: Optional[List[str]] = None,
                    **_: Any) -> Dict[str, Any]:
        return self._run(datalog_code=datalog_code, facts=facts)


class RegulogComplianceChain:
    """Retrieve -> verify -> format, as one async call."""

    def __init__(
        self,
        retriever: Optional[RegulogRegulationRetriever] = None,
        verifier: Optional[RegulogComplianceTool] = None,
    ):
        if not LANGCHAIN_AVAILABLE:
            raise ImportError(_INSTALL_HINT)
        self.retriever = retriever or RegulogRegulationRetriever()
        self.verifier = verifier or RegulogComplianceTool()

    def __call__(self, inputs: Dict[str, Any]) -> Dict[str, Any]:
        """Run the chain synchronously."""
        return _run_sync(self.arun(inputs))

    async def arun(self, inputs: Dict[str, Any]) -> Dict[str, Any]:
        """Run the chain asynchronously."""
        scenario = inputs.get("scenario", "")
        regulations = await self.retriever.ainvoke({"query": scenario, "top_k": 5})
        result = await self.verifier.averify(
            scenario, inputs.get("client_profile") or {}, regulations,
        )
        result["regulations_retrieved"] = [r["id"] for r in regulations]
        return {"response": format_verdict(result), "regulations": regulations, **result}


class RegulogToolMiddleware(AgentMiddleware):
    """LangChain 1.x middleware that checks each tool call before it runs.

    Pass it to ``create_agent(..., middleware=[RegulogToolMiddleware(gate)])``
    and every tool call is verified with regulog first. A call is only handed
    to the tool when the verdict is ``released``; otherwise the tool does not
    run and the model gets an error ``ToolMessage`` with the verdict text,
    which cites the rules that fired and the proof ID.

    ``describe(tool_name, args)`` returns the scenario to verify; by default
    the call's ``scenario`` argument is used, or else the tool name and JSON
    arguments. The client profile is the gate's pinned profile, else the
    call's ``client_profile`` argument. ``tools`` names the tools to check;
    ``None`` (the default) checks every tool.

    The middleware fails closed: an exception while describing the call or
    checking it blocks the call, and the decision is recorded in
    ``gate.decisions`` either way.
    """

    def __init__(
        self,
        gate: Optional[ComplianceGate] = None,
        describe: Optional[Callable[[str, Dict[str, Any]], str]] = None,
        tools: Optional[Collection[str]] = None,
    ):
        if not LANGCHAIN_MIDDLEWARE_AVAILABLE:
            raise ImportError(_MIDDLEWARE_INSTALL_HINT)
        super().__init__()
        self.gate = gate or ComplianceGate()
        self.describe = describe
        # Not ``self.tools``: AgentMiddleware reserves that for tools the
        # middleware itself provides to the agent.
        self._checked_tools = set(tools) if tools is not None else None

    def _scenario(self, name: str, args: Dict[str, Any]) -> str:
        if self.describe is not None:
            return self.describe(name, args)
        if isinstance(args.get("scenario"), str):
            return args["scenario"]
        return f"{name}({json.dumps(args, sort_keys=True, default=str)})"

    def _blocked(self, request: Any, payload: Dict[str, Any]) -> Any:
        return ToolMessage(
            content=format_verdict(payload),
            tool_call_id=request.tool_call["id"],
            name=request.tool_call["name"],
            status="error",
        )

    def _checked(self, name: str) -> bool:
        return self._checked_tools is None or name in self._checked_tools

    async def awrap_tool_call(self, request: Any, handler: Callable[..., Any]) -> Any:
        """Check the call with regulog; only a released call reaches the tool."""
        name = request.tool_call["name"]
        if not self._checked(name):
            return await handler(request)
        args = request.tool_call.get("args") or {}
        try:
            scenario = self._scenario(name, args)
            payload = await self.gate.acheck(scenario, args.get("client_profile"))
        except Exception as exc:  # fail closed
            payload = error_payload(f"could not check the action: {exc}")
            self.gate.decisions.append({"scenario": None, **payload})
        if payload.get("compliant") and payload.get("verdict") == "released":
            return await handler(request)
        return self._blocked(request, payload)

    def wrap_tool_call(self, request: Any, handler: Callable[..., Any]) -> Any:
        """Sync form of :meth:`awrap_tool_call`."""
        name = request.tool_call["name"]
        if not self._checked(name):
            return handler(request)
        args = request.tool_call.get("args") or {}
        try:
            scenario = self._scenario(name, args)
            payload = self.gate.check(scenario, args.get("client_profile"))
        except Exception as exc:  # fail closed
            payload = error_payload(f"could not check the action: {exc}")
            self.gate.decisions.append({"scenario": None, **payload})
        if payload.get("compliant") and payload.get("verdict") == "released":
            return handler(request)
        return self._blocked(request, payload)


__all__ = [
    "ComplianceGate",
    "RegulogComplianceTool",
    "RegulogToolMiddleware",
    "RegulogRegulationRetriever",
    "RegulogDatalogExecutor",
    "RegulogComplianceChain",
]
