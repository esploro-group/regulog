"""Offline tests for Haystack's native before_tool hook."""

import asyncio
import os
from types import SimpleNamespace
from unittest.mock import AsyncMock, Mock

import pytest

os.environ.setdefault("HAYSTACK_TELEMETRY_ENABLED", "False")
pytest.importorskip("haystack")
from haystack import component  # noqa: E402
from haystack.components.agents import Agent  # noqa: E402
from haystack.dataclasses import ChatMessage, ToolCall  # noqa: E402
from haystack.hooks.human_in_the_loop import ConfirmationHook, ToolExecutionDecision  # noqa: E402
from haystack.tools import Tool  # noqa: E402

from regulog_integrations import RegulogConfirmationStrategy  # noqa: E402
from regulog_integrations.base import ComplianceGate  # noqa: E402

CALL = dict(
    tool_name="buy",
    tool_description="Place an order",
    tool_params={"amount": 5},
    tool_call_id="order-1",
    confirmation_strategy_context={"session": "test"},
)


def gate(verdict):
    verify = AsyncMock()
    if verdict == "error":
        verify.side_effect = RuntimeError("offline")
    else:
        verify.return_value = SimpleNamespace(
            verdict=verdict,
            compliant=verdict == "released",
            violations=[],
            regulations_cited=[],
            proof_id="p-123",
        )
    return ComplianceGate(verifier=SimpleNamespace(verify=verify))


@pytest.mark.parametrize("verdict", ["released", "blocked", "escalated", "unknown", "error"])
def test_verdict(verdict):
    strategy = RegulogConfirmationStrategy(gate(verdict))
    for result in (strategy.run(**CALL), asyncio.run(strategy.run_async(**CALL))):
        assert result.execute is (verdict == "released")
        assert result.tool_call_id == "order-1"
        assert ("offline" if verdict == "error" else "p-123") in result.feedback
    assert strategy.gate.decisions[0]["scenario"] == 'buy({"amount": 5})'


@pytest.mark.parametrize("verdict", ["escalated", "blocked", "error", "sink_error"])
def test_delegate_only_real_escalations(verdict):
    approval = ToolExecutionDecision("buy", True, "order-1")
    delegate = Mock()
    delegate.run.return_value = approval
    delegate.run_async = AsyncMock(return_value=approval)
    policy = gate("escalated" if verdict == "sink_error" else verdict)
    if verdict == "sink_error":
        policy.on_decision = Mock(side_effect=RuntimeError("sink failed"))
    strategy = RegulogConfirmationStrategy(policy, on_escalated="delegate", delegate=delegate)
    assert strategy.run(**CALL).execute is (verdict == "escalated")
    assert (asyncio.run(strategy.run_async(**CALL))).execute is (verdict == "escalated")
    if verdict == "escalated":
        delegate.run.assert_called_once_with(**CALL)
        delegate.run_async.assert_awaited_once_with(**CALL)
    else:
        delegate.run.assert_not_called()
        delegate.run_async.assert_not_awaited()


def test_hook_round_trip(monkeypatch):
    monkeypatch.setenv("HAYSTACK_DESERIALIZATION_ALLOWLIST", "regulog_integrations.haystack")
    hook = ConfirmationHook(confirmation_strategies={"*": RegulogConfirmationStrategy()})
    assert ConfirmationHook.from_dict(hook.to_dict()).to_dict() == hook.to_dict()
    with pytest.raises(ValueError, match="custom"):
        RegulogConfirmationStrategy(gate("blocked")).to_dict()


@component
class ScriptedGenerator:
    @component.output_types(replies=list[ChatMessage])
    def run(self, messages: list[ChatMessage], tools=None, **kwargs):
        if len(messages) == 1:
            call = ToolCall(tool_name="buy", arguments={"amount": 5}, id="order-1")
            reply = ChatMessage.from_assistant(tool_calls=[call])
        else:
            reply = ChatMessage.from_assistant("Done")
        return {"replies": [reply]}


@pytest.mark.parametrize("verdict", ["blocked", "released"])
def test_agent_tool_execution(verdict):
    calls = []

    def buy(amount: int) -> str:
        calls.append(amount)
        return "ordered"

    tool = Tool(
        name="buy",
        description="Place an order",
        function=buy,
        parameters={"type": "object", "properties": {"amount": {"type": "integer"}}},
    )
    policy = gate(verdict)
    hook = ConfirmationHook(confirmation_strategies={"*": RegulogConfirmationStrategy(policy)})
    agent = Agent(chat_generator=ScriptedGenerator(), tools=[tool], hooks={"before_tool": [hook]})
    agent.run(messages=[ChatMessage.from_user("Buy five")])
    assert len(policy.decisions) == 1
    assert calls == ([5] if verdict == "released" else [])
