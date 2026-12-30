# Claude Agent SDK

> A `PreToolUse` hook that denies a tool call unless regulog releases it, regulog's tools as an in-process MCP server, and an options preset that wires both into a [Claude Agent SDK](https://docs.claude.com/en/api/agent-sdk) session.

Tested with `claude-agent-sdk` 0.1.71 (locked) and 0.2.195 (newest), at the SDK boundary: a real `ClaudeSDKClient` session in which a scripted transport plays the Claude Code CLI's side of the control protocol. The SDK's own hook registry, control-protocol handler and MCP server run; no CLI and no API key are used. Not exercised: Claude choosing a tool, and the CLI applying the `deny` decision. See the [compatibility matrix](index.md#compatibility).

---

## Install

From a regulog source checkout with [uv](https://docs.astral.sh/uv/) installed,
run this at the repository root (regulog is not on PyPI):

```bash
uv sync --frozen --package regulog-integrations --extra claude    # claude-agent-sdk>=0.1.63, Python 3.10+
```

Run scripts with `uv run --no-sync python your_script.py`. Gates and verification
with supplied rules do not need retrieval. For the retrieval examples below, use:

```bash
uv sync --frozen --package regulog-integrations --extra claude --extra search
```

The `search` extra installs `regulog-search` and its ML dependencies. A custom
`search_tool` can be supplied without it. See [installation options](../getting-started/installation.md).

A live session also needs the Claude Code CLI and credentials, per the SDK docs.

Source: [`regulog_integrations/claude_sdk.py`](https://github.com/esploro-group/regulog/blob/main/packages/regulog-integrations/src/regulog_integrations/claude_sdk.py), [`regulog_integrations/agent_sdk_config.py`](https://github.com/esploro-group/regulog/blob/main/packages/regulog-integrations/src/regulog_integrations/agent_sdk_config.py).

The snippets on this page run in order from the repo root (they are executed by `tests/test_docs.py`), except those marked as needing a live LLM.

---

## Guard tool calls: `RegulogToolGuard`

```python
import json
from regulog_integrations.base import ComplianceGate
from regulog_integrations.claude_sdk import RegulogToolGuard

rules = json.load(open("examples/data/fca_sample_regulations.json"))
gate = ComplianceGate(regulations=rules, client_profile={"knowledge_score": 2, "is_retail": True})

guard = RegulogToolGuard(
    gate=gate,
    matcher="mcp__broker__place_order",  # SDK matcher syntax, e.g. "Bash|Write"
    describe=lambda tool_name, args: f"Buy £{args['amount']:,} of {args['product']}",
)

# What the SDK calls before the CLI runs a matching tool:
decision = await guard(
    {"hook_event_name": "PreToolUse", "tool_name": "mcp__broker__place_order",
     "tool_input": {"product": "Bitcoin", "amount": 50000}},
    "toolu_1", None,
)
print(decision["hookSpecificOutput"]["permissionDecision"])        # deny
print(decision["hookSpecificOutput"]["permissionDecisionReason"])  # BLOCKED ... [COBS_22_2_1R] ... Proof ID
```

The hook denies the call unless the verdict is `released`; an unknown product, a malformed input or a verifier error also denies it. A released call gets no permission decision, so your session's own permission rules still apply, and the proof ID is passed back as `additionalContext`. `describe(tool_name, tool_input)` returns the scenario to verify; by default it is the input's `scenario` field, or the tool name and JSON input.

`guard.hooks()` is the `hooks=` mapping for `ClaudeAgentOptions`; `guard.hook_matcher()` is the single `HookMatcher`.

## regulog's tools over MCP: `RegulogMcpServer`

```python
from regulog_integrations.claude_sdk import RegulogMcpServer

server = RegulogMcpServer(regulations=rules)
print(server.allowed_tools())
# ['mcp__regulog__regulation_search', 'mcp__regulog__compliance_verify', 'mcp__regulog__grounded_response']

verify = server.get_tools()["compliance_verify"]  # the same tools as plain async callables
result = await verify(scenario="I want to invest £50,000 in Bitcoin",
                      client_profile={"knowledge_score": 2, "is_retail": True})
print(result["verdict"], result["regulations_cited"], result["proof_id"])
```

`RegulogMcpServer(search_tool=None, verifier=None, regulations=None, client_profile=None, name="regulog")`. `sdk_server()` returns the `McpSdkServerConfig` built with `claude_agent_sdk.create_sdk_mcp_server`; tools return their result as JSON text, and an exception as an `is_error` result.

| Tool | Arguments | Returns |
| --- | --- | --- |
| `regulation_search` | `query`, `top_k` | list of `{id, title, text, authority}` |
| `compliance_verify` | `scenario`, `client_profile` | the result dict; never raises |
| `grounded_response` | `compliance_result` | text with the verdict, cited regulation IDs and the proof ID |

## Put it together: `RegulogAgentOptions`

```python
from regulog_integrations.claude_sdk import RegulogAgentOptions

options = RegulogAgentOptions(mcp_server=server, guard=guard).to_sdk_options()
print(options.allowed_tools, list(options.hooks))
```

<!-- doctest: live-llm -->
```python
from claude_agent_sdk import query

async for message in query(prompt="Can my client put £50,000 into Bitcoin?", options=options):
    print(message)
```

See [Reference → Agent SDK config](../reference/agent-sdk.md) for every option.

## Runnable offline example

See [`examples/finance/claude_sdk_order_gate.py`](https://github.com/esploro-group/regulog/blob/main/examples/finance/claude_sdk_order_gate.py) for a self-contained script that pulls `compliance_verify` from `RegulogMcpServer().get_tools()`, gates a stub `place_order` tool, blocks a retail crypto order while allowing an index-fund order, and verifies both proof records without an API key or network access:

```bash
uv run python examples/finance/claude_sdk_order_gate.py
```

---

## Troubleshooting

| Symptom | Cause | Fix |
| --- | --- | --- |
| `ImportError: claude-agent-sdk is not installed` | Extra not installed, or Python 3.9. | `uv sync --frozen --package regulog-integrations --extra claude` on Python 3.10+. |
| `TypeError: ... unexpected keyword argument 'skills'` | `claude-agent-sdk` older than 0.1.63. | Upgrade the SDK. |
| The guard never fires | `matcher` does not match the tool name. | MCP tools are named `mcp__<server>__<tool>`. |
| Skills not picked up | `.claude/skills/` is not in the session's `cwd`. | Run from the regulog repo root, or copy the skill packs into your project. |

## Tests

```bash
uv run pytest packages/regulog-integrations/tests/test_e2e_claude.py
```
