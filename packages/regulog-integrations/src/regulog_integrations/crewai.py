"""CrewAI integration for regulog.

Wraps regulog as CrewAI tools, an Agent, Tasks and a Crew. The compliance
agent gets two real tools (``regulog_regulation_search`` and
``regulog_compliance``), so the verdict it reports comes from regulog, not
from the model.

Use :class:`RegulogToolCallHook` to check calls before execution, or wrap
an individual tool with ``ComplianceGate.guard``.

From the regulog checkout root: ``uv sync --frozen --package regulog-integrations --extra crewai``
"""

import json
from typing import Any, Callable, Collection, Dict, List, Mapping, Optional, Type

from pydantic import BaseModel, Field

from regulog_core import ComplianceVerifier, ClientProfile  # noqa: F401
from regulog_integrations._search import SearchTool, default_search_tool

from regulog_integrations.base import ComplianceGate, _run_sync, error_payload, verify_payload

try:
    from crewai import Agent, Task, Crew
    from crewai.tools import BaseTool as CrewBaseTool
    CREWAI_AVAILABLE = True
except ImportError:
    CREWAI_AVAILABLE = False
    Agent = None
    Task = None
    Crew = None
    CrewBaseTool = object

# Tool-call hooks arrived in a later CrewAI release than the tools above, so an
# older CrewAI keeps the tools working and only the hook is unavailable.
try:
    from crewai.hooks import register_before_tool_call_hook, unregister_before_tool_call_hook
    CREWAI_HOOKS_AVAILABLE = True
except ImportError:
    CREWAI_HOOKS_AVAILABLE = False
    register_before_tool_call_hook = None
    unregister_before_tool_call_hook = None

_INSTALL_HINT = (
    "CrewAI is not installed. From the regulog checkout root, run: "
    "uv sync --frozen --package regulog-integrations --extra crewai"
)


class RegulogToolCallHook:
    """Check CrewAI tool calls before execution, optionally limited to named tools.

    CrewAI shows the agent a generic block message. Inspect gate.decisions for
    the verdict, reasons and proof ID. Use a with block to remove the global
    hook when the crew finishes, including when kickoff raises.
    """

    def __init__(
        self,
        gate: Optional[ComplianceGate] = None,
        describe: Optional[Callable[[str, Dict[str, Any]], str]] = None,
        tools: Optional[Collection[str]] = None,
    ) -> None:
        if not CREWAI_AVAILABLE:
            raise ImportError(_INSTALL_HINT)
        if not CREWAI_HOOKS_AVAILABLE:
            raise ImportError(
                "This CrewAI version has no tool-call hooks (crewai.hooks). "
                "Upgrade CrewAI, or wrap each tool with ComplianceGate.guard."
            )
        self.gate = gate if gate is not None else ComplianceGate()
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

    def __call__(self, context: Any) -> Optional[bool]:
        """Return False to block a call or None to let CrewAI continue."""
        try:
            name = context.tool_name
            if self.tools is not None and name not in self.tools:
                return None

            args = context.tool_input
            scenario = self._scenario(name, args)
            profile = self.gate.client_profile
            if profile is None:
                profile = args.get("client_profile")
            payload = self.gate.check(scenario, profile)
            if payload.get("compliant") is True and payload.get("verdict") == "released":
                return None
            return False
        except Exception as exc:
            # CrewAI can continue after a hook exception. Block explicitly and
            # keep potentially sensitive tool inputs out of the error message.
            payload = error_payload(f"regulog guard error: {type(exc).__name__}")
            self.gate.decisions.append({"scenario": None, **payload})
            return False

    def register(self) -> None:
        """Install this hook globally in CrewAI."""
        register_before_tool_call_hook(self)

    def unregister(self) -> None:
        """Remove this hook without disturbing other hooks."""
        unregister_before_tool_call_hook(self)

    def __enter__(self) -> "RegulogToolCallHook":
        self.register()
        return self

    def __exit__(self, exc_type: Any, exc_value: Any, traceback: Any) -> None:
        self.unregister()


class _ComplianceArgs(BaseModel):
    scenario: str = Field(description="The proposed action or recommendation, in plain words.")
    client_profile: Dict[str, Any] = Field(
        default_factory=dict,
        description=(
            "Client facts: knowledge_score (1-5), liquid_assets, age, "
            "risk_tolerance (low/medium/high), is_retail (bool)."
        ),
    )


class _SearchArgs(BaseModel):
    query: str = Field(description="What to search the regulations for.")
    top_k: int = Field(default=5, description="How many regulations to return.")


class RegulogComplianceCrewTool(CrewBaseTool):
    """CrewAI tool that verifies a scenario and returns the result dict.

    Never raises: a verifier error returns an ``escalated`` result. Pass
    ``regulations=`` for a fixed rule set, or a ``verifier`` wired to a search
    tool; ``client_profile=`` pins the profile so the model cannot change it.
    """

    name: str = "regulog_compliance"
    description: str = (
        "Verify whether a proposed investment action is compliant with regulations. "
        "Returns compliant, verdict (released/blocked/escalated), violations with "
        "regulation_ids, and proof_id. Act only if compliant is true."
    )
    args_schema: Type[BaseModel] = _ComplianceArgs

    def __init__(
        self,
        verifier: Optional[ComplianceVerifier] = None,
        regulations: Optional[List[Any]] = None,
        client_profile: Optional[Mapping[str, Any]] = None,
        **kwargs: Any,
    ):
        if not CREWAI_AVAILABLE:
            raise ImportError(_INSTALL_HINT)
        super().__init__(**kwargs)
        self._verifier = verifier or ComplianceVerifier()
        self._regulations = regulations
        self._pinned_profile = client_profile

    def _run(self, scenario: str, client_profile: Optional[Dict[str, Any]] = None,
             **_: Any) -> Dict[str, Any]:
        profile = self._pinned_profile if self._pinned_profile is not None else client_profile
        return _run_sync(verify_payload(self._verifier, scenario, profile, self._regulations))


class RegulogSearchCrewTool(CrewBaseTool):
    """CrewAI tool that retrieves relevant regulations for a query."""

    name: str = "regulog_regulation_search"
    description: str = "Search financial regulations; returns id, title, text and authority."
    args_schema: Type[BaseModel] = _SearchArgs

    def __init__(self, search_tool: Optional[SearchTool] = None, **kwargs: Any):
        if not CREWAI_AVAILABLE:
            raise ImportError(_INSTALL_HINT)
        super().__init__(**kwargs)
        self._search_tool = search_tool or default_search_tool("crewai")

    def _run(self, query: str, top_k: int = 5, **_: Any) -> List[Dict[str, Any]]:
        results = _run_sync(self._search_tool.search(query, top_k=top_k))
        return [
            {"id": r.id, "title": r.title, "text": r.text, "authority": r.authority}
            for r in results
        ]


class ComplianceAgent:
    """CrewAI Agent pre-configured for regulatory compliance."""

    DEFAULT_ROLE = "Regulatory Compliance Advisor"
    DEFAULT_GOAL = (
        "Ensure all investment recommendations are mathematically proven compliant "
        "with applicable financial regulations."
    )
    DEFAULT_BACKSTORY = (
        "You are a senior compliance officer with deep expertise in FCA regulations. "
        "You never make recommendations without verifying them with the regulog_compliance "
        "tool. You cite specific regulation IDs and the proof ID in every response."
    )

    def __init__(
        self,
        role: Optional[str] = None,
        goal: Optional[str] = None,
        backstory: Optional[str] = None,
        llm: Optional[Any] = None,
        tools: Optional[List[Any]] = None,
        verbose: bool = False,
    ):
        if not CREWAI_AVAILABLE:
            raise ImportError(_INSTALL_HINT)
        self.agent = Agent(
            role=role or self.DEFAULT_ROLE,
            goal=goal or self.DEFAULT_GOAL,
            backstory=backstory or self.DEFAULT_BACKSTORY,
            verbose=verbose,
            allow_delegation=False,
            llm=llm,
            tools=tools or [],
        )


class RegulationSearchTask:
    """CrewAI Task: retrieve the regulations relevant to ``{scenario}``."""

    def __init__(self, search_tool: Optional[SearchTool] = None, agent: Optional[Any] = None):
        if not CREWAI_AVAILABLE:
            raise ImportError(_INSTALL_HINT)
        self.search_tool = search_tool or default_search_tool("crewai")
        self.task = Task(
            description=(
                "Use the regulog_regulation_search tool to find the regulations relevant "
                "to this investment scenario: {scenario}. Return their IDs, titles and text."
            ),
            expected_output="A list of relevant regulations with id, title, text, and authority.",
            agent=agent,
        )


class ComplianceVerifyTask:
    """CrewAI Task: verify ``{scenario}`` for ``{client_profile}`` with regulog."""

    def __init__(self, verifier: Optional[ComplianceVerifier] = None, agent: Optional[Any] = None):
        if not CREWAI_AVAILABLE:
            raise ImportError(_INSTALL_HINT)
        self.verifier = verifier or ComplianceVerifier()
        self.task = Task(
            description=(
                "Call the regulog_compliance tool with scenario={scenario} and "
                "client_profile={client_profile}. Report its verdict, every violation with "
                "its regulation IDs, and the proof ID. Do not recommend the investment "
                "unless compliant is true."
            ),
            expected_output="The regulog verdict, cited regulation IDs, and the proof ID.",
            agent=agent,
        )


class ComplianceCrew:
    """Pre-built CrewAI Crew: one compliance agent, search then verify.

    The agent carries :class:`RegulogSearchCrewTool` and
    :class:`RegulogComplianceCrewTool` built from ``search_tool`` and
    ``verifier``. Pass ``regulations=`` to verify against a fixed rule set
    instead of the search results. ``llm=`` is any CrewAI LLM (or a
    ``crewai.BaseLLM`` stub in tests).
    """

    def __init__(
        self,
        search_tool: Optional[SearchTool] = None,
        verifier: Optional[ComplianceVerifier] = None,
        llm: Optional[Any] = None,
        regulations: Optional[List[Any]] = None,
        verbose: bool = False,
    ):
        if not CREWAI_AVAILABLE:
            raise ImportError(_INSTALL_HINT)
        search_tool = search_tool or default_search_tool("crewai")
        verifier = verifier or ComplianceVerifier(search_tool=search_tool)
        self.tools = [
            RegulogSearchCrewTool(search_tool=search_tool),
            RegulogComplianceCrewTool(verifier=verifier, regulations=regulations),
        ]
        self.compliance_agent = ComplianceAgent(llm=llm, tools=self.tools, verbose=verbose)
        self.search_task = RegulationSearchTask(search_tool=search_tool, agent=self.compliance_agent.agent)
        self.verify_task = ComplianceVerifyTask(verifier=verifier, agent=self.compliance_agent.agent)
        self.crew = Crew(
            agents=[self.compliance_agent.agent],
            tasks=[self.search_task.task, self.verify_task.task],
            verbose=verbose,
        )

    def kickoff(self, inputs: Optional[Dict[str, Any]] = None) -> Any:
        """Run the crew. ``inputs`` needs ``scenario``; ``client_profile`` defaults to ``{}``."""
        inputs = dict(inputs or {})
        inputs.setdefault("client_profile", {})
        return self.crew.kickoff(inputs=inputs)


__all__ = [
    "ComplianceGate",
    "RegulogToolCallHook",
    "RegulogComplianceCrewTool",
    "RegulogSearchCrewTool",
    "ComplianceAgent",
    "RegulationSearchTask",
    "ComplianceVerifyTask",
    "ComplianceCrew",
]
