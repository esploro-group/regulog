"""Run a real Microsoft Agent Framework tool loop with scripted, offline responses."""

import hashlib
import json
from unittest.mock import AsyncMock

import pytest

af = pytest.importorskip("agent_framework")

from regulog_integrations.agent_framework import (
    RegulogApprovalAudit,
    RegulogFunctionMiddleware,
    regulog_middleware,
)
from regulog_integrations.base import ComplianceGate

pytestmark = pytest.mark.asyncio


class ScriptedClient(af.FunctionInvocationLayer, af.BaseChatClient):
    """Ask for one tool call, then finish without contacting a model."""

    def __init__(self, arguments):
        super().__init__()
        self.call = af.Content.from_function_call("order-1", "place_order", arguments=arguments)
        self.turns = 0

    async def _inner_get_response(self, *, messages, stream, options, **kwargs):
        self.turns += 1
        content = self.call if self.turns == 1 else "done"
        return af.ChatResponse(messages=[af.Message("assistant", [content])])


@pytest.fixture
def gate(regulations, e2e):
    return ComplianceGate(regulations=regulations, client_profile=e2e.NOVICE)


@pytest.fixture
def describe(e2e):
    return lambda name, args: e2e.describe_order(**args)


async def run_order(book, args, middleware):
    client = ScriptedClient(args)
    agent = af.Agent(client=client, tools=[book.place_order], middleware=[middleware])
    response = await agent.run("Place the order.")
    results = [
        c.result
        for message in response.messages
        for c in message.contents
        if c.type == "function_result"
    ]
    assert len(results) == 1
    return results[0], client.turns


@pytest.mark.parametrize("on_block, turns", [("return", 2), ("terminate", 1)])
async def test_blocked(book, gate, describe, e2e, on_block, turns):
    guard = RegulogFunctionMiddleware(gate, describe, on_block=on_block)
    result, actual_turns = await run_order(book, e2e.BLOCK, guard)
    e2e.assert_blocked_text(result)
    e2e.assert_blocked_payload(gate.decisions[-1])
    assert book.placed == []
    assert actual_turns == turns


async def test_released(book, gate, describe, e2e):
    gate.client_profile = e2e.EXPERIENCED
    result, _ = await run_order(book, e2e.RELEASE, RegulogFunctionMiddleware(gate, describe))
    assert "ORDER PLACED" in result
    assert gate.decisions[-1]["verdict"] == "released"
    assert book.placed == [e2e.RELEASE]


@pytest.mark.parametrize("failure", ["unknown", "verifier", "describe", "check"])
async def test_escalation_prevents_execution(book, gate, describe, e2e, failure):
    def fail(*args):
        raise RuntimeError("private details")

    if failure == "verifier":
        gate.verifier = e2e.FailingVerifier()
    elif failure == "describe":
        describe = fail
    elif failure == "check":
        gate.acheck = fail
    args = e2e.UNKNOWN if failure == "unknown" else e2e.RELEASE
    result, _ = await run_order(book, args, RegulogFunctionMiddleware(gate, describe))
    assert "ESCALATED" in result
    assert "private details" not in result
    assert gate.decisions[-1]["verdict"] == "escalated"
    assert book.placed == []


async def test_default_scenario_and_single_tool_name(book, gate, e2e):
    guard = RegulogFunctionMiddleware(gate, tools="place_order")
    await run_order(book, e2e.BLOCK, guard)
    assert gate.decisions[-1]["scenario"] == f"place_order({json.dumps(e2e.BLOCK, sort_keys=True)})"

    scenario = e2e.describe_order(**e2e.BLOCK)
    context = af.FunctionInvocationContext(
        function=af.tool(book.place_order), arguments={"scenario": scenario}
    )
    call_next = AsyncMock()
    await guard.process(context, call_next)
    call_next.assert_not_awaited()
    assert gate.decisions[-1]["scenario"] == scenario
    e2e.assert_blocked_text(context.result)


async def test_unselected_tool_runs_without_a_check(book, gate, e2e):
    guard = RegulogFunctionMiddleware(gate, tools=["other"])
    await run_order(book, e2e.BLOCK, guard)
    assert gate.decisions == []
    assert book.placed == [e2e.BLOCK]


async def test_approval_and_replay(book, gate, describe, e2e, tmp_path):
    args = e2e.RELEASE
    gate.client_profile = e2e.EXPERIENCED
    middleware = regulog_middleware(gate, describe, proof_dir=tmp_path)
    audit = next(m for m in middleware if isinstance(m, RegulogApprovalAudit))
    tool = af.tool(approval_mode="always_require")(book.place_order)
    agent = af.Agent(client=ScriptedClient(args), tools=[tool], middleware=middleware)
    session = agent.create_session()
    response = await agent.run("Place the order.", session=session)
    request = response.user_input_requests[0]
    assert book.placed == gate.decisions == audit.records == []

    reply = af.Message("user", [request.to_function_approval_response(approved=True)])
    await agent.run(reply, session=session)
    assert book.placed == [args]
    assert len(gate.decisions) == 1
    approval = gate.decisions[0]["approval"]
    assert approval["approved"] is True
    assert approval["request_id"] == request.id
    assert approval["call_id"] == request.function_call.call_id
    assert approval["session_id"] == session.session_id
    assert gate.decisions[0]["verdict"] == "released"

    # A subsequent turn may include the response again as history.
    await agent.run([reply, af.Message("user", ["Continue."])], session=session)
    assert len(audit.records) == 1
    record = audit.records[0]
    canonical = json.dumps(args, sort_keys=True, separators=(",", ":"), ensure_ascii=False).encode()
    assert record["inputs"] == {
        "tool": "place_order",
        "request_id": request.id,
        "call_id": request.function_call.call_id,
        "session_id": session.session_id,
        "trace_id": None,
        "arguments_sha256": hashlib.sha256(canonical).hexdigest(),
        "arguments_canonical_form": "sha256/json-sorted-compact-utf8/v1",
    }
    assert record["verdict"] == {"kind": "tool_approval", "approved": True}
    assert args["product"] not in json.dumps(record)
    (path,) = tmp_path.glob("*.json")
    assert json.loads(path.read_text()) == record


async def test_canonical_arguments_and_multiple_responses():
    audit = RegulogApprovalAudit()
    responses = []
    for rid, arguments in [("a", '{"z": 2, "a": "£"}'), ("b", {"a": "£", "z": 2})]:
        call = af.Content.from_function_call(rid, "place_order", arguments=arguments)
        responses.append(af.Content.from_function_approval_response(False, rid, call))
    context = af.AgentContext(
        agent=af.Agent(client=ScriptedClient({})), messages=[af.Message("user", responses)]
    )
    call_next = AsyncMock()
    await audit.process(context, call_next)
    call_next.assert_awaited_once()
    expected = hashlib.sha256('{"a":"£","z":2}'.encode()).hexdigest()
    assert [r["inputs"]["arguments_sha256"] for r in audit.records] == [expected, expected]
    assert [r["inputs"]["request_id"] for r in audit.records] == ["a", "b"]
    assert [r["inputs"]["call_id"] for r in audit.records] == ["a", "b"]
    assert [r["inputs"]["session_id"] for r in audit.records] == [None, None]
    assert [r["inputs"]["trace_id"] for r in audit.records] == [None, None]
    for record in audit.records:
        assert record["inputs"]["arguments_canonical_form"] == "sha256/json-sorted-compact-utf8/v1"


async def test_canonical_form_name_rederives_the_digest():
    from regulog_integrations.agent_framework import CANONICAL_ARGUMENTS_FORM, canonical_arguments

    audit = RegulogApprovalAudit()
    call = af.Content.from_function_call("c1", "place_order", arguments={"a": "£", "z": 2})
    context = af.AgentContext(
        agent=af.Agent(client=ScriptedClient({})),
        messages=[
            af.Message("user", [af.Content.from_function_approval_response(True, "r1", call)])
        ],
    )
    await audit.process(context, AsyncMock())
    (record,) = audit.records
    assert record["inputs"]["arguments_canonical_form"] == CANONICAL_ARGUMENTS_FORM
    assert record["inputs"]["call_id"] == "c1"
    rehashed = hashlib.sha256(canonical_arguments({"a": "£", "z": 2}).encode("utf-8")).hexdigest()
    assert record["inputs"]["arguments_sha256"] == rehashed


async def test_session_id_recorded_on_audit_context():
    audit = RegulogApprovalAudit()
    call = af.Content.from_function_call("c2", "place_order", arguments={"a": 1})
    session = af.AgentSession(session_id="sess-42")
    context = af.AgentContext(
        agent=af.Agent(client=ScriptedClient({})),
        messages=[
            af.Message("user", [af.Content.from_function_approval_response(True, "r2", call)])
        ],
        session=session,
    )
    await audit.process(context, AsyncMock())
    (record,) = audit.records
    assert record["inputs"]["session_id"] == "sess-42"
    assert record["inputs"]["call_id"] == "c2"
