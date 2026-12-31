"""End-to-end offline tests for RegulogIntervention with Strands Agents."""

from __future__ import annotations

import json
from collections.abc import AsyncIterable
from typing import Any

import pytest

strands = pytest.importorskip("strands", reason="strands-agents not installed")
from strands import Agent, tool  # noqa: E402
from strands.models import Model  # noqa: E402

from regulog_integrations.base import ComplianceGate  # noqa: E402
from regulog_integrations.strands_agents import RegulogIntervention  # noqa: E402


class ScriptedModel(Model):
    """Deterministic Strands Model yielding scripted tool calls and capturing tool results."""

    def __init__(self, turns: list[list[tuple[str, dict[str, Any]]]]) -> None:
        self._turns = list(turns)
        self._config: dict[str, Any] = {"model_id": "scripted-offline"}
        self.tool_results: list[str] = []

    def update_config(self, **model_config: Any) -> None:
        self._config.update(model_config)

    def get_config(self) -> dict[str, Any]:
        return dict(self._config)

    def structured_output(
        self, output_model: Any, prompt: Any, system_prompt: str | None = None, **kwargs: Any
    ) -> Any:
        raise NotImplementedError("structured_output is not used in test_e2e_strands")

    async def stream(
        self,
        messages: Any,
        tool_specs: Any = None,
        system_prompt: Any = None,
        **kwargs: Any,
    ) -> AsyncIterable[dict[str, Any]]:
        for msg in reversed(messages):
            if msg.get("role") == "user":
                for block in msg.get("content", []):
                    if isinstance(block, dict) and "toolResult" in block:
                        for item in block["toolResult"].get("content", []):
                            if isinstance(item, dict) and "text" in item:
                                self.tool_results.append(item["text"])
                break

        yield {"messageStart": {"role": "assistant"}}
        if self._turns:
            calls = self._turns.pop(0)
            for idx, (name, args) in enumerate(calls):
                yield {
                    "contentBlockStart": {
                        "start": {"toolUse": {"toolUseId": f"tu-{idx}-{name}", "name": name}}
                    }
                }
                yield {"contentBlockDelta": {"delta": {"toolUse": {"input": json.dumps(args)}}}}
                yield {"contentBlockStop": {}}
            yield {"messageStop": {"stopReason": "tool_use"}}
        else:
            yield {"contentBlockStart": {"start": {}}}
            yield {"contentBlockDelta": {"delta": {"text": "done"}}}
            yield {"contentBlockStop": {}}
            yield {"messageStop": {"stopReason": "end_turn"}}
        yield {
            "metadata": {
                "usage": {"inputTokens": 1, "outputTokens": 1, "totalTokens": 2},
                "metrics": {"latencyMs": 1},
            }
        }


def _make_tools(book: Any) -> tuple[Any, Any, list[str]]:
    health_calls: list[str] = []

    @tool
    def place_order(product: str, amount: int) -> str:
        """Place a buy order for the client."""
        return book.place_order(product, amount)

    @tool
    def health_check() -> str:
        """Read-only health check."""
        health_calls.append("ok")
        return "healthy"

    return place_order, health_check, health_calls


def test_blocked_scenario_never_runs_tool(regulations: Any, book: Any, e2e: Any) -> None:
    gate = ComplianceGate(regulations=regulations, client_profile=e2e.NOVICE)
    place_order, _, _ = _make_tools(book)
    model = ScriptedModel([[("place_order", e2e.BLOCK)]])
    handler = RegulogIntervention(
        gate=gate,
        tools=["place_order"],
        describe=lambda _name, args: e2e.describe_order(**args),
    )

    agent = Agent(model=model, tools=[place_order], interventions=[handler])
    agent("Buy £50,000 of Bitcoin")

    assert book.placed == []
    assert len(gate.decisions) == 1
    assert model.tool_results[0].startswith("DENIED:")
    assert "Proof ID:" in model.tool_results[0]
    e2e.assert_blocked_text(model.tool_results[0])


def test_released_scenario_runs_tool_once(regulations: Any, book: Any, e2e: Any) -> None:
    gate = ComplianceGate(regulations=regulations, client_profile=e2e.EXPERIENCED)
    place_order, _, _ = _make_tools(book)
    model = ScriptedModel([[("place_order", e2e.RELEASE)]])
    handler = RegulogIntervention(
        gate=gate,
        tools=["place_order"],
        describe=lambda _name, args: e2e.describe_order(**args),
    )

    agent = Agent(model=model, tools=[place_order], interventions=[handler])
    agent("Buy £15,000 of global equity index fund")

    assert book.placed == [e2e.RELEASE]
    assert len(gate.decisions) == 1


def test_escalated_confirm_and_resume_yes_and_no(regulations: Any, book: Any, e2e: Any) -> None:
    gate = ComplianceGate(regulations=regulations, client_profile=e2e.NOVICE)
    place_order, _, _ = _make_tools(book)

    model_yes = ScriptedModel([[("place_order", e2e.UNKNOWN)]])
    handler = RegulogIntervention(
        gate=gate,
        tools=["place_order"],
        describe=lambda _name, args: e2e.describe_order(**args),
        on_escalated="confirm",
    )
    agent_yes = Agent(model=model_yes, tools=[place_order], interventions=[handler])
    paused = agent_yes("Buy £5,000 of a mystery product")

    assert paused.stop_reason == "interrupt"
    assert book.placed == []

    resumed_yes = agent_yes(
        [{"interruptResponse": {"interruptId": paused.interrupts[0].id, "response": "yes"}}]
    )
    assert resumed_yes.stop_reason != "interrupt"
    assert book.placed == [e2e.UNKNOWN]

    book.placed.clear()
    model_no = ScriptedModel([[("place_order", e2e.UNKNOWN)]])
    agent_no = Agent(model=model_no, tools=[place_order], interventions=[handler])
    paused_no = agent_no("Buy £5,000 of a mystery product")
    assert paused_no.stop_reason == "interrupt"

    agent_no(
        [{"interruptResponse": {"interruptId": paused_no.interrupts[0].id, "response": "no"}}]
    )
    assert book.placed == []
    assert any(res.startswith("CONFIRMATION_FAILED:") for res in model_no.tool_results)


def test_verifier_error_fails_closed(book: Any, e2e: Any) -> None:
    gate = ComplianceGate(verifier=e2e.FailingVerifier(), regulations=[])
    place_order, _, _ = _make_tools(book)
    model = ScriptedModel([[("place_order", e2e.RELEASE)]])
    handler = RegulogIntervention(
        gate=gate,
        tools=["place_order"],
        describe=lambda _name, args: e2e.describe_order(**args),
    )

    agent = Agent(model=model, tools=[place_order], interventions=[handler])
    agent("Buy £15,000 of global equity index fund")

    assert book.placed == []
    assert model.tool_results[0].startswith("DENIED:")


def test_unlisted_tool_runs_without_regulog_check(regulations: Any, book: Any, e2e: Any) -> None:
    gate = ComplianceGate(regulations=regulations, client_profile=e2e.NOVICE)
    place_order, health_check, health_calls = _make_tools(book)
    model = ScriptedModel([[("health_check", {})]])
    handler = RegulogIntervention(gate=gate, tools=["place_order"])

    agent = Agent(model=model, tools=[place_order, health_check], interventions=[handler])
    agent("Run health check")

    assert health_calls == ["ok"]
    assert gate.decisions == []
