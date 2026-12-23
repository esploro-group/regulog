"""End to end: regulog inside a real PydanticAI agent.

The model is PydanticAI's own ``FunctionModel`` replaying scripted tool calls
and final outputs, so no API key or network is used. The agent loop, typed
tool argument validation, output validation and retries are PydanticAI's.
The model's own decision-making is not exercised.
"""

import importlib.util
import json
import sys
from pathlib import Path

import pytest

pytest.importorskip("pydantic_ai", reason="pydantic-ai not installed")

from pydantic import BaseModel
from pydantic_ai import Agent, UnexpectedModelBehavior
from pydantic_ai.messages import (
    ModelResponse,
    TextPart,
    ToolCallPart,
    ToolReturnPart,
)
from pydantic_ai.models.function import FunctionModel

from regulog_integrations.base import ComplianceGate
from regulog_integrations.pydantic_ai import (
    RegulogComplianceTool,
    RegulogOutputGuard,
    RegulogRegulationRetriever,
)

ROOT = Path(__file__).resolve().parents[3]


def _tool_model(name, args):
    """A scripted model that calls one tool, then repeats the tool's answer."""

    def respond(messages, info):
        returns = [
            part
            for message in messages
            for part in getattr(message, "parts", [])
            if isinstance(part, ToolReturnPart)
        ]
        if returns:
            content = returns[-1].content
            if not isinstance(content, str):
                content = json.dumps(content, default=str)
            return ModelResponse(parts=[TextPart(content=content)])
        return ModelResponse(parts=[ToolCallPart(tool_name=name, args=args)])

    return FunctionModel(respond)


def _output_model(*outputs):
    """A scripted model that returns each dict as the agent's typed output."""
    script = iter(outputs)

    def respond(messages, info):
        args = next(script)
        name = info.output_tools[0].name if info.output_tools else "final_result"
        return ModelResponse(parts=[ToolCallPart(tool_name=name, args=args)])

    return FunctionModel(respond)


def run_tool_agent(tools, name, args):
    agent = Agent(_tool_model(name, args), tools=tools)
    result = agent.run_sync("Please act on the client's request.")
    return result.output


class Recommendation(BaseModel):
    product: str
    amount: int


def describe_recommendation(recommendation):
    return f"Recommend buying £{recommendation.amount:,} of {recommendation.product} for the client"


@pytest.fixture
def guarded(regulations, book, e2e):
    gate = ComplianceGate(regulations=regulations, client_profile=e2e.NOVICE)
    tool = gate.guard(book.place_order, describe=e2e.describe_order)
    return gate, tool


def test_guarded_action_blocked_in_agent(guarded, book, e2e):
    gate, tool = guarded
    out = run_tool_agent([tool], "place_order", e2e.BLOCK)
    e2e.assert_blocked_text(out)
    e2e.assert_blocked_payload(gate.decisions[-1])
    assert book.placed == []


def test_guarded_action_released_in_agent(guarded, book, e2e):
    gate, tool = guarded
    gate.client_profile = e2e.EXPERIENCED
    out = run_tool_agent([tool], "place_order", e2e.RELEASE)
    assert out.startswith("ORDER PLACED")
    assert gate.decisions[-1]["verdict"] == "released"
    assert book.placed == [e2e.RELEASE]


def test_guarded_action_unknown_product_fails_closed(guarded, book, e2e):
    _, tool = guarded
    out = run_tool_agent([tool], "place_order", e2e.UNKNOWN)
    assert "ESCALATED" in out
    assert book.placed == []


def test_guarded_action_verifier_error_fails_closed(book, e2e):
    gate = ComplianceGate(verifier=e2e.FailingVerifier(), regulations=[])
    tool = gate.guard(book.place_order, describe=e2e.describe_order)
    out = run_tool_agent([tool], "place_order", e2e.RELEASE)
    assert "ESCALATED" in out and "rule engine unavailable" in out
    assert book.placed == []


def test_typed_pydantic_order_arguments_are_validated_and_guarded(regulations, e2e):
    class Order(BaseModel):
        product: str
        amount: int

    placed = []

    def place_order(order: Order) -> str:
        """Place a buy order for the client."""
        placed.append(order)
        return f"ORDER PLACED: {order.product} x {order.amount}"

    gate = ComplianceGate(regulations=regulations, client_profile=e2e.NOVICE)
    tool = gate.guard(
        place_order,
        describe=lambda order: f"Buy £{order.amount:,} of {order.product} for the client",
    )
    out = run_tool_agent([tool], "place_order", {"order": e2e.BLOCK})
    e2e.assert_blocked_text(out)
    assert placed == []

    gate.client_profile = e2e.EXPERIENCED
    out = run_tool_agent([tool], "place_order", {"order": e2e.RELEASE})
    assert out.startswith("ORDER PLACED")
    assert len(placed) == 1
    assert placed[0].product == e2e.RELEASE["product"]


def test_compliance_tool_in_agent_blocks_and_releases(regulations, e2e):
    tool = RegulogComplianceTool(regulations=regulations).as_tool()
    blocked = json.loads(
        run_tool_agent(
            [tool],
            "regulog_compliance",
            {"scenario": "Buy £50,000 of Bitcoin", "client_profile": e2e.NOVICE},
        )
    )
    e2e.assert_blocked_payload(blocked)

    released = json.loads(
        run_tool_agent(
            [tool],
            "regulog_compliance",
            {
                "scenario": "Buy £15,000 of a global equity index fund",
                "client_profile": e2e.EXPERIENCED,
            },
        )
    )
    assert released["verdict"] == "released" and released["compliant"] is True


def test_retriever_tool_in_agent(regulations):
    from regulog_search import ZVectorSearchTool

    search = ZVectorSearchTool()
    search.load_regulations(regulations)
    tool = RegulogRegulationRetriever(search_tool=search).as_tool()
    out = run_tool_agent(
        [tool],
        "regulog_regulation_retriever",
        {"query": "crypto promotion", "top_k": 3},
    )
    results = json.loads(out)
    assert any(result["id"] == "COBS_22_2_1R" for result in results)


def test_output_guard_blocks_then_accepts_retry(regulations, e2e):
    gate = ComplianceGate(regulations=regulations, client_profile=e2e.NOVICE)
    guard = RegulogOutputGuard(gate, describe=describe_recommendation)
    agent = Agent(
        _output_model(
            {"product": "Bitcoin", "amount": 50000},
            {"product": "a global equity index fund", "amount": 15000},
        ),
        output_type=Recommendation,
        retries=1,
    )
    agent.output_validator(guard)

    result = agent.run_sync("Recommend an investment for the client.")
    assert result.output.product == "a global equity index fund"
    assert [decision["verdict"] for decision in gate.decisions] == ["blocked", "released"]

    contents = [
        str(getattr(part, "content", ""))
        for message in result.all_messages()
        for part in getattr(message, "parts", [])
    ]
    assert any("BLOCKED" in content and e2e.CRYPTO_RULE in content for content in contents)


def test_output_guard_releases_in_agent(regulations, e2e):
    gate = ComplianceGate(regulations=regulations, client_profile=e2e.EXPERIENCED)
    guard = RegulogOutputGuard(gate, describe=describe_recommendation)
    agent = Agent(
        _output_model({"product": "a global equity index fund", "amount": 15000}),
        output_type=Recommendation,
    )
    agent.output_validator(guard)

    result = agent.run_sync("Recommend an investment for the client.")
    assert result.output == Recommendation(product="a global equity index fund", amount=15000)
    assert gate.decisions[-1]["verdict"] == "released"


def test_output_guard_never_returns_blocked_output(regulations, e2e):
    gate = ComplianceGate(regulations=regulations, client_profile=e2e.NOVICE)
    guard = RegulogOutputGuard(gate, describe=describe_recommendation)
    agent = Agent(
        _output_model(
            {"product": "Bitcoin", "amount": 50000},
            {"product": "Bitcoin", "amount": 50000},
        ),
        output_type=Recommendation,
        retries=1,
    )
    agent.output_validator(guard)

    with pytest.raises(UnexpectedModelBehavior):
        agent.run_sync("Recommend an investment for the client.")
    assert gate.decisions[-1]["verdict"] == "blocked"
    assert gate.decisions[-1]["compliant"] is False


def test_output_guard_unknown_product_fails_closed(regulations, e2e):
    gate = ComplianceGate(regulations=regulations, client_profile=e2e.NOVICE)
    guard = RegulogOutputGuard(gate, describe=describe_recommendation)
    agent = Agent(
        _output_model(
            {"product": "a mystery product", "amount": 5000},
            {"product": "a mystery product", "amount": 5000},
        ),
        output_type=Recommendation,
        retries=1,
    )
    agent.output_validator(guard)

    with pytest.raises(UnexpectedModelBehavior):
        agent.run_sync("Recommend an investment for the client.")
    assert gate.decisions[-1]["verdict"] == "escalated"


def test_output_guard_verifier_error_fails_closed(e2e):
    gate = ComplianceGate(verifier=e2e.FailingVerifier(), regulations=[])
    guard = RegulogOutputGuard(gate, describe=describe_recommendation)
    agent = Agent(
        _output_model(
            {"product": "a global equity index fund", "amount": 15000},
            {"product": "a global equity index fund", "amount": 15000},
        ),
        output_type=Recommendation,
        retries=1,
    )
    agent.output_validator(guard)

    with pytest.raises(UnexpectedModelBehavior):
        agent.run_sync("Recommend an investment for the client.")
    assert gate.decisions[-1]["compliant"] is False
    assert "rule engine unavailable" in gate.decisions[-1]["escalation_reasons"][0]


def test_finance_example_runs_without_api_key():
    module_path = ROOT / "examples" / "finance" / "pydantic_ai_adviser.py"
    spec = importlib.util.spec_from_file_location("pydantic_ai_adviser_example", module_path)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module
    spec.loader.exec_module(module)

    results = module.run()
    assert results[0]["verdict"] == "blocked"
    assert results[0]["placed"] is False
    assert results[1]["verdict"] == "released"
    assert results[1]["placed"] is True
