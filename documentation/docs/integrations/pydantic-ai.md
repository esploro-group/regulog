# PydanticAI

> regulog as PydanticAI typed tools and an output validator. Give the agent the verifier and the regulation retriever as `Tool`s, guard an action with `ComplianceGate`, and check the agent's final output before it is returned.

Tested with `pydantic-ai-slim` 2.83.0 (locked and newest): a real `Agent` driven by PydanticAI's `FunctionModel` (scripted tool calls and outputs, no API key). See the [compatibility matrix](index.md#compatibility).

---

## Install

From a regulog source checkout with [uv](https://docs.astral.sh/uv/) installed,
run this at the repository root (regulog is not on PyPI):

```bash
uv sync --frozen --package regulog-integrations --extra pydantic-ai
```

Run scripts with `uv run --no-sync python your_script.py`. Gates and verification
with supplied rules do not need retrieval. For the retrieval examples below, use:

```bash
uv sync --frozen --package regulog-integrations --extra pydantic-ai --extra search
```

The `search` extra installs `regulog-search` and its ML dependencies. A custom
`search_tool` can be supplied without it. See [installation options](../getting-started/installation.md).

The extra installs the PydanticAI core (`pydantic-ai-slim`). Add `pydantic-ai` (or a
provider extra such as `pydantic-ai-slim[openai]`) if you want a model provider SDK.

Source: [`regulog_integrations/pydantic_ai.py`](https://github.com/esploro-group/regulog/blob/main/packages/regulog-integrations/src/regulog_integrations/pydantic_ai.py).

The snippets on this page run in order from the repo root (they are executed by `tests/test_docs.py`).
See [`examples/finance/pydantic_ai_adviser.py`](https://github.com/esploro-group/regulog/blob/main/examples/finance/pydantic_ai_adviser.py) for a complete offline finance example: a retail Bitcoin order is blocked and an experienced client's index-fund order is released.

---

## Guard an action tool

Wrap the function that acts with `ComplianceGate`. The wrapped function keeps its
name, docstring and typed signature, so PydanticAI builds the tool schema from it.
The action only runs when regulog releases the call; otherwise the tool returns the
verdict, citing the rule that fired and the proof ID, so the agent sees why.

```python
import json
from regulog_integrations.base import ComplianceGate

rules = json.load(open("examples/data/fca_sample_regulations.json"))
gate = ComplianceGate(regulations=rules, client_profile={"knowledge_score": 2, "is_retail": True})

def place_order(product: str, amount: int) -> str:
    """Place a buy order for the client."""
    return f"order placed: {product} x {amount}"

order_tool = gate.guard(
    place_order, describe=lambda product, amount: f"Buy £{amount:,} of {product}"
)
print(order_tool("Bitcoin", 50000))
```

```text
Action 'place_order' was not run.
BLOCKED: regulog found a violation.
  - [COBS_22_2_1R] Violation: violation_crypto(CLIENT)
Proof ID: REGULOG-...
```

Pass the guarded function straight to `Agent(tools=[...])`. An unknown product or a
verifier error also stops the action (`ESCALATED: ...`). Pass `on_block="raise"` to
`ComplianceGate` to raise `ComplianceBlocked` instead.

```python
from pydantic_ai import Agent
from pydantic_ai.messages import ModelResponse, TextPart, ToolCallPart, ToolReturnPart
from pydantic_ai.models.function import FunctionModel

def scripted_tool_model(name, args):
    """A FunctionModel that calls one tool, then repeats the tool's answer."""
    def respond(messages, info):
        returns = [
            part for message in messages
            for part in getattr(message, "parts", [])
            if isinstance(part, ToolReturnPart)
        ]
        if returns:
            return ModelResponse(parts=[TextPart(content=str(returns[-1].content))])
        return ModelResponse(parts=[ToolCallPart(tool_name=name, args=args)])
    return FunctionModel(respond)

agent = Agent(
    scripted_tool_model("place_order", {"product": "Bitcoin", "amount": 50000}),
    tools=[order_tool],
)
print(agent.run_sync("Buy Bitcoin for the client.").output)
```

## Check a scenario: `RegulogComplianceTool`

`RegulogComplianceTool` is a PydanticAI `Tool` the model can call. It returns the
shared result dict; it never raises (a verifier error gives `escalated`). Call
`as_tool()` to get the `Tool` to put in `Agent(tools=[...])`.

```python
from regulog_integrations.pydantic_ai import RegulogComplianceTool

tool = RegulogComplianceTool(regulations=rules)
result = await tool(
    scenario="I want to invest £50,000 in Bitcoin",
    client_profile={"knowledge_score": 2, "is_retail": True},
)
print(result["verdict"], result["regulations_cited"], result["proof_id"])

check_tool = RegulogComplianceTool(regulations=rules).as_tool()
print(check_tool.name)
```

| | |
| --- | --- |
| `name` | `"regulog_compliance"` |
| Arguments the model sees | `scenario: str`, `client_profile: dict` |
| Constructor | `RegulogComplianceTool(verifier=None, regulations=None, client_profile=None)` |
| Returns | the result dict: `compliant`, `verdict` (`released` / `blocked` / `escalated`), `violations` (each with `regulation_ids`), `regulations_cited`, `regulations_considered`, `escalation_reasons`, `proof_id`, ... |

The rules come from you, not the model: pass `regulations=` or a `verifier` wired
to a search tool. `client_profile=` pins the profile. With no rules the verdict is
`escalated` (fail closed), and a verifier error returns `escalated` with the error
in `escalation_reasons`. To call it without going through PydanticAI, `await
tool(scenario, client_profile)` or `await tool.averify(scenario, client_profile)`.

## Guard the final output: `RegulogOutputGuard`

`RegulogOutputGuard` is a PydanticAI output validator
(`agent.output_validator(...)`). When the agent's output is not released it raises
`ModelRetry` with the verdict, so the model can try again; if retries are exhausted
the run fails, so a non-compliant output is never returned. Every check is recorded
in `gate.decisions`; an error while describing or checking the output fails closed.

```python
from pydantic import BaseModel
from regulog_integrations.pydantic_ai import RegulogOutputGuard

class Recommendation(BaseModel):
    product: str
    amount: int

guard = RegulogOutputGuard(
    gate,
    describe=lambda r: f"Recommend buying £{r.amount:,} of {r.product} for the client",
)

def scripted_output_model(*outputs):
    script = iter(outputs)
    def respond(messages, info):
        name = info.output_tools[0].name if info.output_tools else "final_result"
        return ModelResponse(parts=[ToolCallPart(tool_name=name, args=next(script))])
    return FunctionModel(respond)

guarded_agent = Agent(
    scripted_output_model(
        {"product": "Bitcoin", "amount": 50000},
        {"product": "a global equity index fund", "amount": 15000},
    ),
    output_type=Recommendation,
    retries=1,
)
guarded_agent.output_validator(guard)
print(guarded_agent.run_sync("Recommend an investment for the client.").output)
```

The first recommendation is blocked; the model is retried with the verdict text and
the second one is released. Without `describe=`, a string output is verified as-is,
an output with a `scenario` attribute uses that, and any other value is rendered as
JSON (Pydantic models) or `str(output)`. The client profile is the gate's pinned
profile, else a `client_profile` on the output (dict or attribute) when present.

## Search regulations: `RegulogRegulationRetriever`

`RegulogRegulationRetriever` wraps `ZVectorSearchTool` as a PydanticAI `Tool` named
`regulog_regulation_retriever`. `compliance_tools(...)` returns both tools at once.

```python
from regulog_search import ZVectorSearchTool
from regulog_integrations.pydantic_ai import RegulogRegulationRetriever, compliance_tools

search = ZVectorSearchTool()
search.load_regulations(rules)
retriever = RegulogRegulationRetriever(search_tool=search)
print([r["id"] for r in await retriever("crypto promotion", top_k=3)])
print([t.name for t in compliance_tools(regulations=rules)])
```

- `RegulogRegulationRetriever` (`regulog_regulation_retriever`): `query`, `top_k` → list of `{id, title, text, domain, rule_type, authority, relevance_score}`.
- `compliance_tools(search_tool=None, verifier=None, regulations=None, client_profile=None)`: the retriever and compliance tools as a list of `Tool`s.

## Use them in an agent

<!-- doctest: live-llm -->
```python
live_agent = Agent("openai:gpt-4o-mini", tools=[order_tool, check_tool])
live_agent.run_sync("Buy £50,000 of Bitcoin for my client.")
```

Type the action's arguments as a Pydantic model and the guard keeps the schema:

```python
class Order(BaseModel):
    product: str
    amount: int

def place_typed_order(order: Order) -> str:
    """Place a buy order for the client."""
    return f"order placed: {order.product} x {order.amount}"

typed_order_tool = gate.guard(
    place_typed_order,
    describe=lambda order: f"Buy £{order.amount:,} of {order.product}",
)
print(typed_order_tool(Order(product="Bitcoin", amount=50000)))
```

---

## Troubleshooting

| Symptom | Cause | Fix |
| --- | --- | --- |
| `ImportError: PydanticAI is not installed` | Extra not installed. | `uv sync --frozen --package regulog-integrations --extra pydantic-ai` |
| Every verdict is `escalated` | No rules reached the verifier. | Pass `regulations=` or a verifier with a loaded search tool. |
| The run raises `UnexpectedModelBehavior` | The output guard blocked the output on every attempt. | That is fail-closed; give the model the verdict and retry with a compliant recommendation. |
| The agent never calls the tool | The model ignored it. | Guard the action itself with `ComplianceGate`: then the action cannot run unchecked, whatever the model does. |

## Tests

```bash
uv run pytest packages/regulog-integrations/tests/test_e2e_pydantic_ai.py packages/regulog-integrations/tests/test_pydantic_ai_adapter.py
```
