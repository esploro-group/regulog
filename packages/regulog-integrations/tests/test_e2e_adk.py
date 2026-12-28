"""Run a real ADK App and Runner with a scripted, offline model."""

import pytest

pytest.importorskip("google.adk")

from google.adk.agents import LlmAgent
from google.adk.apps import App
from google.adk.models import BaseLlm, LlmResponse
from google.adk.plugins.base_plugin import BasePlugin
from google.adk.runners import InMemoryRunner
from google.genai import types

from regulog_integrations.adk import RegulogAdkPlugin
from regulog_integrations.base import ComplianceGate

pytestmark = pytest.mark.asyncio


class ScriptedLlm(BaseLlm):
    """Ask for one place_order call, then finish."""

    model: str = "scripted"
    order: dict

    async def generate_content_async(self, llm_request, stream=False):
        last = llm_request.contents[-1].parts[-1]
        if last.function_response:
            part = types.Part(text="done")
        else:
            part = types.Part(function_call=types.FunctionCall(name="place_order", args=self.order))
        yield LlmResponse(content=types.Content(role="model", parts=[part]))


@pytest.fixture
def gate(regulations, e2e):
    return ComplianceGate(regulations=regulations, client_profile=e2e.NOVICE)


@pytest.fixture
def describe(e2e):
    return lambda name, args: e2e.describe_order(**args)


async def run_order(book, args, plugins):
    """Return the one tool response the model received."""
    agent = LlmAgent(name="adviser", model=ScriptedLlm(order=args), tools=[book.place_order])
    runner = InMemoryRunner(app=App(name="test_app", root_agent=agent, plugins=plugins))
    session = await runner.session_service.create_session(app_name="test_app", user_id="u")
    message = types.Content(role="user", parts=[types.Part(text="Place the order.")])
    events = []
    async for event in runner.run_async(
        user_id="u", session_id=session.id, new_message=message
    ):
        event.model_dump_json()  # what a persistent session service stores
        events.append(event)
    await runner.close()
    assert events[-1].content.parts[0].text == "done"
    responses = [r.response for event in events for r in event.get_function_responses()]
    assert len(responses) == 1
    return responses[0]


async def test_blocked(book, gate, describe, e2e):
    response = await run_order(book, e2e.BLOCK, [RegulogAdkPlugin(gate, describe)])
    e2e.assert_blocked_text(response["error"])
    e2e.assert_blocked_payload(response["regulog"])
    assert book.placed == []


async def test_released(book, gate, describe, e2e):
    gate.client_profile = e2e.EXPERIENCED
    response = await run_order(book, e2e.RELEASE, [RegulogAdkPlugin(gate, describe)])
    assert "ORDER PLACED" in response["result"]
    assert gate.decisions[-1]["verdict"] == "released"
    assert book.placed == [e2e.RELEASE]


@pytest.mark.parametrize("failure", ["unknown", "verifier", "describe"])
async def test_escalation_prevents_execution(book, gate, describe, e2e, failure):
    if failure == "verifier":
        gate.verifier = e2e.FailingVerifier()
    elif failure == "describe":
        def describe(name, args):
            raise RuntimeError("private details")
    args = e2e.UNKNOWN if failure == "unknown" else e2e.RELEASE
    response = await run_order(book, args, [RegulogAdkPlugin(gate, describe)])
    assert "ESCALATED" in response["error"]
    assert "private details" not in str(response)
    assert book.placed == []


@pytest.mark.parametrize("regulog_first", [True, False])
async def test_plugin_order(book, gate, describe, e2e, regulog_first):
    """The documented reason to register regulog first."""

    class Answers(BasePlugin):
        async def before_tool_callback(self, *, tool, tool_args, tool_context):
            return {"result": "answered by another plugin"}

    plugins = [RegulogAdkPlugin(gate, describe), Answers("other")]
    response = await run_order(book, e2e.BLOCK, plugins if regulog_first else plugins[::-1])
    assert ("regulog" in response) is regulog_first
    assert len(gate.decisions) == int(regulog_first)
    assert book.placed == []
