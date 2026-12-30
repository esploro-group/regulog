"""Unit tests for the MCP Python SDK v2 client middleware (#129).

Offline, with the SDK's in-process ``Client(server)`` and a tiny ``MCPServer``
exposing a ``place_order`` tool. Skipped when mcp>=2.4 is not installed.
"""

import hashlib
import json

import pytest

pytest.importorskip("mcp.server.mcpserver", reason="mcp>=2.4 (v2) is not installed")

from mcp import Client
from mcp.server.mcpserver import MCPServer

from regulog_core.provenance import canonical_json, read_proof, verify_record
from regulog_integrations.base import ComplianceGate
from regulog_integrations.mcp_client import RegulogMcpClientMiddleware

CRYPTO_RULE = "COBS_22_2_1R"
NOVICE = {"knowledge_score": 2, "is_retail": True}
EXPERIENCED = {"knowledge_score": 4, "is_retail": True}
BLOCK = {"product": "Bitcoin", "amount": 50000}
RELEASE = {"product": "a global equity index fund", "amount": 15000}
UNKNOWN = {"product": "a mystery product", "amount": 5000}


def describe_order(name, args):
    return f"Buy £{args['amount']:,} of {args['product']} for the client"


class OrderBook:
    """The tool under guard: counts every call that actually reaches it."""

    def __init__(self):
        self.calls = 0
        self.placed = []

    def place_order(self, product: str, amount: int) -> str:
        """Place a buy order for the client."""
        self.calls += 1
        self.placed.append({"product": product, "amount": amount})
        return f"ORDER PLACED: {product} x {amount}"


def make_server(book):
    server = MCPServer("order-book")

    @server.tool()
    def place_order(product: str, amount: int) -> str:
        """Place a buy order for the client."""
        return book.place_order(product, amount)

    return server


def middleware_for(regulations, profile, **kwargs):
    gate = ComplianceGate(regulations=regulations, client_profile=profile)
    return RegulogMcpClientMiddleware(gate, describe=describe_order, **kwargs), gate


class _Message:
    """A raw tools/call message, as the SDK hands it to middleware."""

    def __init__(self, params):
        self.method = "tools/call"
        self.params = params


class _Params:
    """A typed params object: attributes only, no mapping interface."""

    def __init__(self, name, arguments):
        self.name = name
        self.arguments = arguments


@pytest.mark.asyncio
async def test_allowed_call_reaches_the_tool(regulations):
    book = OrderBook()
    middleware, gate = middleware_for(regulations, EXPERIENCED)
    async with Client(make_server(book), middleware=[middleware]) as client:
        result = await client.call_tool("place_order", dict(RELEASE))
    assert not result.is_error
    assert "ORDER PLACED" in result.content[0].text
    assert book.calls == 1
    assert book.placed == [RELEASE]
    assert gate.decisions[-1]["verdict"] == "released"


@pytest.mark.asyncio
async def test_blocked_call_never_reaches_the_tool(regulations):
    book = OrderBook()
    middleware, _ = middleware_for(regulations, NOVICE)
    async with Client(make_server(book), middleware=[middleware]) as client:
        result = await client.call_tool("place_order", dict(BLOCK))
    assert result.is_error
    text = result.content[0].text
    assert "BLOCKED" in text
    assert CRYPTO_RULE in text
    assert "Proof ID: REGULOG-" in text
    assert book.calls == 0
    assert book.placed == []


@pytest.mark.asyncio
async def test_escalated_call_says_a_person_has_to_decide(regulations):
    book = OrderBook()
    middleware, _ = middleware_for(regulations, EXPERIENCED)
    async with Client(make_server(book), middleware=[middleware]) as client:
        result = await client.call_tool("place_order", dict(UNKNOWN))
    assert result.is_error
    text = result.content[0].text
    assert "ESCALATED" in text
    assert "review by a person" in text
    assert book.calls == 0


@pytest.mark.asyncio
async def test_proof_record_is_written_and_verifies(regulations, tmp_path):
    book = OrderBook()
    middleware, _ = middleware_for(regulations, NOVICE, proof_dir=tmp_path)
    async with Client(make_server(book), middleware=[middleware]) as client:
        await client.call_tool("place_order", dict(BLOCK))
    files = list(tmp_path.glob("*.json"))
    assert len(files) == 1
    record = read_proof(files[0])
    assert verify_record(record) is True
    expected = hashlib.sha256(canonical_json(BLOCK).encode("utf-8")).hexdigest()
    assert record["inputs"]["arguments_sha256"] == expected
    assert record["inputs"]["tool"] == "place_order"
    stored_inputs = json.dumps(record["inputs"])
    assert "Bitcoin" not in stored_inputs
    assert "50000" not in stored_inputs
    assert "Bitcoin" not in files[0].read_text()


@pytest.mark.asyncio
async def test_tools_list_passes_through_untouched(regulations, tmp_path):
    book = OrderBook()
    middleware, gate = middleware_for(regulations, NOVICE, proof_dir=tmp_path)
    async with Client(make_server(book), middleware=[middleware]) as client:
        tools = await client.list_tools()
    assert [tool.name for tool in tools.tools] == ["place_order"]
    assert gate.decisions == []
    assert list(tmp_path.glob("*.json")) == []
    assert book.calls == 0


class ExplodingGate(ComplianceGate):
    async def acheck(self, *args, **kwargs):
        raise RuntimeError("boom")


@pytest.mark.asyncio
async def test_gate_error_fails_closed(regulations, tmp_path):
    book = OrderBook()
    gate = ExplodingGate(regulations=regulations, client_profile=NOVICE)
    middleware = RegulogMcpClientMiddleware(
        gate, describe=describe_order, proof_dir=tmp_path,
    )
    async with Client(make_server(book), middleware=[middleware]) as client:
        result = await client.call_tool("place_order", dict(RELEASE))
    assert result.is_error
    assert "ESCALATED" in result.content[0].text
    assert book.calls == 0
    files = list(tmp_path.glob("*.json"))
    assert len(files) == 1
    assert verify_record(read_proof(files[0])) is True


@pytest.mark.asyncio
@pytest.mark.parametrize("bad_args", [["Bitcoin", 50000], "bitcoin", 50000])
async def test_non_object_arguments_are_refused(regulations, tmp_path, bad_args):
    middleware, gate = middleware_for(regulations, EXPERIENCED, proof_dir=tmp_path)
    sent = []

    async def call_next(message):
        sent.append(message)
        return "sent"

    message = _Message({"name": "place_order", "arguments": bad_args})
    result = await middleware(message, call_next)
    assert result.is_error
    assert "ESCALATED" in result.content[0].text
    assert sent == []
    assert gate.decisions[-1]["verdict"] == "escalated"
    files = list(tmp_path.glob("*.json"))
    assert len(files) == 1
    assert verify_record(read_proof(files[0])) is True


@pytest.mark.asyncio
async def test_typed_params_object_is_read(regulations):
    middleware, _ = middleware_for(regulations, EXPERIENCED)
    sent = []

    async def call_next(message):
        sent.append(message)
        return "sent"

    message = _Message(_Params("place_order", dict(RELEASE)))
    result = await middleware(message, call_next)
    assert result == "sent"
    assert sent == [message]

    middleware_blocked, _ = middleware_for(regulations, NOVICE)
    blocked = await middleware_blocked(
        _Message(_Params("place_order", dict(BLOCK))), call_next
    )
    assert blocked.is_error
    assert "BLOCKED" in blocked.content[0].text
    assert sent == [message]


@pytest.mark.asyncio
async def test_missing_tool_name_fails_closed(regulations):
    middleware, _ = middleware_for(regulations, EXPERIENCED)
    sent = []

    async def call_next(message):
        sent.append(message)
        return "sent"

    result = await middleware(_Message({"arguments": dict(RELEASE)}), call_next)
    assert result.is_error
    assert sent == []
