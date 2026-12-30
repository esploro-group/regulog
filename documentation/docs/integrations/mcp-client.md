# MCP Python SDK v2 Client

`RegulogMcpClientMiddleware` is a client middleware for the official
[MCP Python SDK](https://py.sdk.modelcontextprotocol.io/) v2 `Client`. Pass it to
`Client(..., middleware=[...])` and every `tools/call` the client sends is checked
with regulog before it leaves the process. A released call reaches the server; a
blocked or escalated call does not, and the client gets a `CallToolResult` with
`isError` set, citing the rules that fired and the proof ID.

!!! warning
    The MCP Python SDK marks client middleware as **provisional**: it may change
    in a 2.x minor release. `Client` middleware was added in `mcp` 2.4, which
    needs Python 3.11+. This adapter pins the tested range `mcp>=2.4,<3` (the
    `mcp-client` extra, Python 3.11+).

Source: [`regulog_integrations/mcp_client.py`](https://github.com/esploro-group/regulog/blob/main/packages/regulog-integrations/src/regulog_integrations/mcp_client.py).

## Install

From a regulog source checkout with [uv](https://docs.astral.sh/uv/) installed,
run this at the repository root (regulog is not on PyPI):

```bash
uv sync --frozen --package regulog-integrations --extra mcp-client
```

The adapter lives in `regulog_integrations.mcp_client`; `import regulog_integrations`
still works without the extra. The CLI's `mcp` extra (`mcp>=1.2`) is unchanged.

## Guard every tool call

This snippet runs offline: the client connects to an `MCPServer` in memory.

```python
import json

from mcp import Client
from mcp.server.mcpserver import MCPServer
from regulog_integrations.base import ComplianceGate
from regulog_integrations.mcp_client import RegulogMcpClientMiddleware

rules = json.load(open("examples/data/fca_sample_regulations.json"))
gate = ComplianceGate(regulations=rules, client_profile={"knowledge_score": 2, "is_retail": True})

server = MCPServer("orders")


@server.tool()
def place_order(product: str, amount: int) -> str:
    """Place a buy order for the client."""
    return f"order placed: {product} x {amount}"


middleware = RegulogMcpClientMiddleware(
    gate, describe=lambda name, args: f"Buy £{args['amount']:,} of {args['product']}",
)


async def main():
    async with Client(server, middleware=[middleware]) as client:
        result = await client.call_tool(
            "place_order", {"product": "Bitcoin", "amount": 50000}
        )
    print(result.is_error)
    print(result.content[0].text)


await main()
```

The order is not placed. The result is an error with the verdict text:

```text
True
BLOCKED: regulog found a violation.
  - [COBS_22_2_1R] Violation: violation_crypto(CLIENT)
Proof ID: REGULOG-...
```

## What it checks

- Only `tools/call` messages are checked. Everything else, such as `tools/list`,
  passes through untouched.
- A call is released only when the verdict has both `compliant=True` and
  `verdict="released"`. A blocked call and an escalated call (no rule could vouch
  for the request) are both refused without calling `call_next`, so the server
  never sees the request. The refusal text for an escalation says a person has to
  decide.
- An exception while describing or checking the call fails closed with an
  `escalated` refusal. Every decision is recorded in `gate.decisions`.

## Options

- `gate`, or `verifier`, `regulations` and `client_profile` to build one. Pin the
  profile when callers must not choose it; without one the middleware reads a
  `client_profile` argument from the call.
- `describe(tool_name, arguments)` returns the scenario to check. Without it the
  middleware uses the string `scenario` argument, or falls back to the tool name
  and JSON arguments (the same default as `RegulogToolGuard`).
- `tools` limits the check to the named tools. **Unlisted tools are not checked**
  and run without regulog. By default (`tools=None`) every tool is checked.
- `proof_dir` writes a proof record per checked call with `write_proof`. The
  record's inputs hold the tool name and the SHA-256 of the arguments' canonical
  JSON (`regulog_core.provenance.canonical_json`: sorted keys, compact
  separators, `ensure_ascii=False`), never the raw arguments. `verify_record`
  checks the stored record's `record_sha256`.

!!! warning
    Setting `tools` turns the adapter into a **deny-list-free allow-list**: any
    tool you leave out runs unchecked. This is the one place the adapter does not
    fail closed, so only use `tools` when you mean to let the rest through.

## Tests

```bash
uv run pytest packages/regulog-integrations/tests/test_mcp_client.py
```
