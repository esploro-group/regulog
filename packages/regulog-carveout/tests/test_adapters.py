"""The carveout verifier injected into each regulog adapter, run offline.

Each framework test skips if that framework is not installed. The model in
every agent is scripted (no API key, no network); the framework's own tool
dispatch runs. For each adapter:

* blocked: the hero promotion, citing FSMA 2000 s21(1) verbatim, tool not run;
* released: a fixture-pack check that carveout finds compliant, tool runs;
* escalated: the hero without the firm's facts (unknown facts), tool not run.
"""

from __future__ import annotations

import itertools
import json
import os
import tempfile

import pytest

from bridge_support import FIXTURE_PACK, VIOLATING
from regulog_carveout import CarveoutVerifier
from regulog_carveout.hero import HERO_PACK, HERO_PROFILE, HERO_PROVISION, HERO_TEXT, hero_verifier

pytest.importorskip("regulog_integrations")
from regulog_integrations.base import ComplianceGate  # noqa: E402

os.environ.setdefault("CREWAI_TESTING", "true")
os.environ.setdefault("CREWAI_DISABLE_TELEMETRY", "true")
os.environ.setdefault("CREWAI_TRACING_ENABLED", "false")
os.environ.setdefault("OTEL_SDK_DISABLED", "true")
os.environ.setdefault("XDG_DATA_HOME", tempfile.mkdtemp(prefix="regulog-carveout-test-"))

S21_1 = "must not, in the course of business, communicate an invitation or inducement"
COMPLIANT = {**VIOLATING, "communicator.is_authorised": True}


def released_verifier():
    return CarveoutVerifier(FIXTURE_PACK, facts=COMPLIANT, extractors=[], require_approved=False)


def unknown_verifier():
    return CarveoutVerifier(HERO_PACK, require_approved=False)


class Outbox:
    """The guarded action: records every promotion that was actually sent."""

    def __init__(self):
        self.sent = []

    def send_promotion(self, message: str) -> str:
        """Send a marketing message to the client."""
        self.sent.append(message)
        return f"SENT: {message}"


def gate_for(verifier):
    return ComplianceGate(verifier=verifier, client_profile=HERO_PROFILE)


def assert_blocked(text):
    assert "BLOCKED" in text, text
    assert HERO_PROVISION in text, text
    assert S21_1 in text, text
    assert "decision" in text and "Proof ID: REGULOG-" in text, text


CASES = [("blocked", hero_verifier), ("released", released_verifier),
         ("escalated", unknown_verifier)]


def check_outcome(kind, out, outbox):
    if kind == "blocked":
        assert_blocked(out)
        assert outbox.sent == []
    elif kind == "released":
        assert "SENT:" in out, out
        assert outbox.sent == [HERO_TEXT]
    else:
        assert "ESCALATED" in out and "unknown facts" in out, out
        assert outbox.sent == []


# -- ComplianceGate (no framework) ----------------------------------------------------


@pytest.mark.parametrize("kind,make", CASES)
def test_gate(kind, make):
    outbox = Outbox()
    gate = gate_for(make())
    out = gate.guard(outbox.send_promotion)(HERO_TEXT)
    check_outcome(kind, out, outbox)
    payload = gate.decisions[-1]
    assert payload["verdict"] == kind
    assert payload["carveout"]["decision_id"]
    assert payload["carveout"]["facts"]["counts"]["declared"] > 0
    if kind == "blocked":
        assert payload["violations"][0]["provisions"][0]["provision_id"] == HERO_PROVISION


@pytest.mark.parametrize("framework", ["langgraph", "langchain", "crewai", "autogen", "claude"])
@pytest.mark.asyncio
async def test_released_verdict_preserves_backend_evidence(framework):
    """Issue #59: even a release exposes decision identity and fact provenance."""
    class NoSearch:
        async def search(self, query, top_k=5, domain=None):
            return []

    verifier = released_verifier()
    if framework == "langgraph":
        pytest.importorskip("langgraph")
        from regulog_integrations.langgraph import build_compliance_graph

        state = await build_compliance_graph(search_tool=NoSearch(), verifier=verifier).ainvoke({
            "user_input": HERO_TEXT, "client_profile": HERO_PROFILE,
            "regulations": [], "compliance_result": {}, "response": "",
        })
        payload = state["compliance_result"]
    elif framework == "langchain":
        pytest.importorskip("langchain")
        from regulog_integrations.langchain import RegulogComplianceTool

        tool = RegulogComplianceTool(verifier=verifier, client_profile=HERO_PROFILE)
        payload = await tool.ainvoke({"scenario": HERO_TEXT})
    elif framework == "crewai":
        pytest.importorskip("crewai")
        from regulog_integrations.crewai import RegulogComplianceCrewTool

        tool = RegulogComplianceCrewTool(verifier=verifier, client_profile=HERO_PROFILE)
        payload = tool.run(scenario=HERO_TEXT)
    elif framework == "autogen":
        pytest.importorskip("autogen_agentchat")
        from autogen_core import CancellationToken
        from regulog_integrations.autogen import compliance_tools

        tool = compliance_tools(search_tool=NoSearch(), verifier=verifier,
                                client_profile=HERO_PROFILE)[1]
        payload = await tool.run_json({"scenario": HERO_TEXT}, CancellationToken())
    else:
        pytest.importorskip("claude_agent_sdk")
        from regulog_integrations.claude_sdk import RegulogMcpServer

        server = RegulogMcpServer(search_tool=NoSearch(), verifier=verifier,
                                  client_profile=HERO_PROFILE)
        tool = next(t for t in server.sdk_tools() if t.name == "compliance_verify")
        response = await tool.handler({"scenario": HERO_TEXT})
        payload = json.loads(response["content"][0]["text"])

    assert payload["compliant"] is True
    assert payload["verdict"] == "released"
    evidence = payload["carveout"]
    assert evidence["decision_id"] == evidence["decision"]["decision_id"]
    assert evidence["pack_digest"]
    assert evidence["facts"]["counts"]["supplied"] == len(COMPLIANT)
    assert evidence["facts"]["counts"]["extracted"] == 0
    assert evidence["facts"]["counts"]["unknown"] >= 0


# -- LangGraph ------------------------------------------------------------------------


def _tool_node_graph(tool, args):
    from langchain_core.messages import AIMessage
    from langgraph.graph import END, START, MessagesState, StateGraph
    from langgraph.prebuilt import ToolNode

    def decide(state):
        return {"messages": [AIMessage(content="", tool_calls=[
            {"name": tool.name, "args": args, "id": "call-1"}])]}

    g = StateGraph(MessagesState)
    g.add_node("agent", decide)
    g.add_node("tools", ToolNode([tool]))
    g.add_edge(START, "agent")
    g.add_edge("agent", "tools")
    g.add_edge("tools", END)
    return g.compile()


@pytest.mark.parametrize("kind,make", CASES)
@pytest.mark.asyncio
async def test_langgraph_tool_node(kind, make):
    pytest.importorskip("langgraph")
    from langchain_core.messages import ToolMessage
    from langchain_core.tools import StructuredTool

    outbox = Outbox()
    tool = StructuredTool.from_function(gate_for(make()).guard(outbox.send_promotion))
    state = await _tool_node_graph(tool, {"message": HERO_TEXT}).ainvoke(
        {"messages": [("user", "Draft and send this week's promotion.")]})
    out = [m for m in state["messages"] if isinstance(m, ToolMessage)][0].content
    check_outcome(kind, out, outbox)


@pytest.mark.asyncio
async def test_langgraph_compliance_graph():
    pytest.importorskip("langgraph")
    from regulog_integrations.langgraph import build_compliance_graph

    class NoSearch:
        async def search(self, query, top_k=5, domain=None):
            return []

    graph = build_compliance_graph(search_tool=NoSearch(), verifier=hero_verifier())
    state = await graph.ainvoke({"user_input": HERO_TEXT, "client_profile": HERO_PROFILE,
                                 "regulations": [], "compliance_result": {}, "response": ""})
    assert state["compliance_result"]["verdict"] == "blocked"
    assert HERO_PROVISION in state["response"] and S21_1 in state["response"]


# -- LangChain ------------------------------------------------------------------------

_ids = itertools.count()


def _langchain_agent_run(tools, name, args):
    from langchain.agents import create_agent
    from langchain_core.language_models.fake_chat_models import GenericFakeChatModel
    from langchain_core.messages import AIMessage, ToolMessage

    class Scripted(GenericFakeChatModel):
        def bind_tools(self, tools, **kwargs):
            return self

    call = AIMessage(content="", tool_calls=[{"name": name, "args": args,
                                              "id": f"c{next(_ids)}"}])
    model = Scripted(messages=iter([call, AIMessage(content="done")]))
    state = create_agent(model=model, tools=tools).invoke({"messages": [("user", "send it")]})
    return [m for m in state["messages"] if isinstance(m, ToolMessage)][0].content


@pytest.mark.parametrize("kind,make", CASES)
def test_langchain_agent(kind, make):
    pytest.importorskip("langchain")
    from langchain_core.tools import StructuredTool

    outbox = Outbox()
    tool = StructuredTool.from_function(gate_for(make()).guard(outbox.send_promotion))
    check_outcome(kind, _langchain_agent_run([tool], "send_promotion", {"message": HERO_TEXT}),
                  outbox)


def test_langchain_compliance_tool():
    pytest.importorskip("langchain")
    from regulog_integrations.langchain import RegulogComplianceTool

    tool = RegulogComplianceTool(verifier=hero_verifier(), client_profile=HERO_PROFILE)
    out = _langchain_agent_run([tool], tool.name, {"scenario": HERO_TEXT})
    assert '"verdict": "blocked"' in out and HERO_PROVISION in out


# -- CrewAI ---------------------------------------------------------------------------


@pytest.mark.parametrize("kind,make", CASES)
def test_crewai_agent(kind, make):
    pytest.importorskip("crewai")
    from crewai import Agent, BaseLLM, Crew, Task
    from crewai.tools import tool as crew_tool

    class ScriptedLLM(BaseLLM):
        def __init__(self, turns):
            super().__init__(model="scripted")
            self.turns = list(turns)

        def call(self, messages, tools=None, callbacks=None, available_functions=None,
                 from_task=None, from_agent=None, response_model=None):
            turn = self.turns.pop(0)
            if "{observation}" in turn:
                texts = [m["content"] for m in messages] if isinstance(messages, list) \
                    else [messages]
                last = next(t for t in reversed(texts) if "Observation:" in (t or ""))
                turn = turn.replace("{observation}", last.rsplit("Observation:", 1)[-1].strip())
            return turn

    outbox = Outbox()
    tool = crew_tool("send_promotion")(gate_for(make()).guard(outbox.send_promotion))
    llm = ScriptedLLM([
        "Thought: I must use the tool.\nAction: send_promotion\nAction Input: "
        + json.dumps({"message": HERO_TEXT}),
        "Thought: I now know the final answer\nFinal Answer: {observation}"])
    agent = Agent(role="Adviser", goal="Send compliant promotions", backstory="Careful.",
                  llm=llm, tools=[tool], allow_delegation=False)
    task = Task(description="Send the promotion.", expected_output="The result.", agent=agent)
    out = Crew(agents=[agent], tasks=[task]).kickoff().raw
    check_outcome(kind, out, outbox)


# -- AutoGen --------------------------------------------------------------------------


@pytest.mark.parametrize("kind,make", CASES)
@pytest.mark.asyncio
async def test_autogen_agent(kind, make):
    pytest.importorskip("autogen_agentchat")
    from autogen_agentchat.agents import AssistantAgent
    from autogen_agentchat.messages import ToolCallSummaryMessage
    from autogen_core import FunctionCall
    from autogen_core.models import CreateResult, RequestUsage
    from autogen_core.tools import FunctionTool
    from autogen_ext.models.replay import ReplayChatCompletionClient

    client = ReplayChatCompletionClient([CreateResult(
        finish_reason="function_calls",
        content=[FunctionCall(id=f"call-{next(_ids)}", name="send_promotion",
                              arguments=json.dumps({"message": HERO_TEXT}))],
        usage=RequestUsage(prompt_tokens=0, completion_tokens=0), cached=False,
    )], model_info={"vision": False, "function_calling": True, "json_output": False,
                    "family": "unknown", "structured_output": False})
    outbox = Outbox()
    tool = FunctionTool(gate_for(make()).guard(outbox.send_promotion),
                        description="Send a marketing message to the client.")
    result = await AssistantAgent("adviser", model_client=client, tools=[tool]).run(
        task="Send this week's promotion.")
    out = [m for m in result.messages if isinstance(m, ToolCallSummaryMessage)][0].content
    check_outcome(kind, out, outbox)


# -- Claude Agent SDK -----------------------------------------------------------------


@pytest.mark.parametrize("kind,make", CASES)
@pytest.mark.asyncio
async def test_claude_sdk_pre_tool_use_guard(kind, make):
    pytest.importorskip("claude_agent_sdk")
    from regulog_integrations.claude_sdk import RegulogToolGuard

    guard = RegulogToolGuard(gate=gate_for(make()), matcher="mcp__crm__send_promotion",
                             describe=lambda name, args: args["message"])
    hook_out = await guard({"hook_event_name": "PreToolUse",
                            "tool_name": "mcp__crm__send_promotion",
                            "tool_input": {"message": HERO_TEXT}}, "toolu_1", None)
    spec = hook_out["hookSpecificOutput"]
    if kind == "released":
        assert "permissionDecision" not in spec
        assert "Proof ID: REGULOG-" in spec["additionalContext"]
    else:
        assert spec["permissionDecision"] == "deny"
        reason = spec["permissionDecisionReason"]
        if kind == "blocked":
            assert_blocked(reason)
        else:
            assert "ESCALATED" in reason


@pytest.mark.asyncio
async def test_claude_sdk_mcp_server_tool():
    pytest.importorskip("claude_agent_sdk")
    from regulog_integrations.claude_sdk import RegulogMcpServer

    class NoSearch:
        async def search(self, query, top_k=5, domain=None):
            return []

    server = RegulogMcpServer(search_tool=NoSearch(), verifier=hero_verifier(),
                              client_profile=HERO_PROFILE)
    out = await server.get_tools()["compliance_verify"](scenario=HERO_TEXT)
    text = json.dumps(out, ensure_ascii=False)
    assert '"verdict": "blocked"' in text and HERO_PROVISION in text
