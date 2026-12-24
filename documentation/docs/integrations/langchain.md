# LangChain

> regulog as LangChain `BaseTool`s, plus a guard and an agent middleware that stop an action tool unless regulog releases it. Works with `langchain.agents.create_agent`, LangGraph's `ToolNode`, and any runnable that takes tools.

Tested with `langchain` 1.2.7 / `langchain-core` 1.2.7 (locked) and 1.7.0 / 1.9.5 (newest): a real `create_agent` agent driven by LangChain's `GenericFakeChatModel` (scripted tool calls, no API key). See the [compatibility matrix](index.md#compatibility).

---

## Install

From a regulog source checkout with [uv](https://docs.astral.sh/uv/) installed,
run this at the repository root (regulog is not on PyPI):

```bash
uv sync --frozen --package regulog-integrations --extra langchain
```

Run scripts with `uv run --no-sync python your_script.py`. Gates and verification
with supplied rules do not need retrieval. For the retrieval examples below, use:

```bash
uv sync --frozen --package regulog-integrations --extra langchain --extra search
```

The `search` extra installs `regulog-search` and its ML dependencies. A custom
`search_tool` can be supplied without it. See [installation options](../getting-started/installation.md).

Source: [`regulog_integrations/langchain.py`](https://github.com/esploro-group/regulog/blob/main/packages/regulog-integrations/src/regulog_integrations/langchain.py).

The snippets on this page run in order from the repo root (they are executed by `tests/test_docs.py`).

---

## Guard an action tool

```python
import json
from langchain_core.tools import StructuredTool
from regulog_integrations.base import ComplianceGate

rules = json.load(open("examples/data/fca_sample_regulations.json"))
gate = ComplianceGate(regulations=rules, client_profile={"knowledge_score": 2, "is_retail": True})

def place_order(product: str, amount: int) -> str:
    """Place a buy order for the client."""
    return f"order placed: {product} x {amount}"

order_tool = StructuredTool.from_function(
    gate.guard(place_order, describe=lambda product, amount: f"Buy £{amount:,} of {product}")
)
print(order_tool.invoke({"product": "Bitcoin", "amount": 50000}))
```

The order is not placed. The tool returns the verdict instead, so the agent sees why:

```text
Action 'place_order' was not run.
BLOCKED: regulog found a violation.
  - [COBS_22_2_1R] Violation: violation_crypto(CLIENT)
Proof ID: REGULOG-...
```

An unknown product or a verifier error also stops the action (`ESCALATED: ...`). Pass `on_block="raise"` to `ComplianceGate` to raise `ComplianceBlocked` instead.

## Guard every tool with middleware

On LangChain 1.x, `RegulogToolMiddleware` checks each tool call an agent makes, so the action tools themselves need no wrapping. A call regulog does not release never runs; the model gets an error `ToolMessage` with the verdict, the rules that fired and the proof ID.

```python
from langchain_core.tools import StructuredTool
from regulog_integrations.langchain import RegulogToolMiddleware

middleware = RegulogToolMiddleware(
    gate, describe=lambda name, args: f"Buy £{args['amount']:,} of {args['product']}",
)
plain_order_tool = StructuredTool.from_function(place_order)
print(type(middleware).__name__, plain_order_tool.name)
```

Pass it to the agent with `create_agent(model, tools=[plain_order_tool], middleware=[middleware])`. Without `describe=`, the scenario is the call's `scenario` argument, or else the tool name and its JSON arguments. `tools=["place_order"]` checks only the named tools; by default every tool is checked. An error while describing or checking a call blocks it (fail closed), and every decision is recorded in `gate.decisions`. The middleware needs `langchain>=1.0`; on older LangChain the rest of this page still works.

## Check a scenario: `RegulogComplianceTool`

```python
from regulog_integrations.langchain import RegulogComplianceTool

tool = RegulogComplianceTool(regulations=rules)
result = tool.invoke({
    "scenario": "I want to invest £50,000 in Bitcoin",
    "client_profile": {"knowledge_score": 2, "is_retail": True},
})
print(result["verdict"], result["regulations_cited"], result["proof_id"])
```

| | |
| --- | --- |
| `name` | `"regulog_compliance"` |
| Arguments the model sees | `scenario: str`, `client_profile: dict` |
| Constructor | `RegulogComplianceTool(verifier=None, regulations=None, client_profile=None)` |
| Returns | the result dict: `compliant`, `verdict` (`released` / `blocked` / `escalated`), `violations` (each with `regulation_ids`), `regulations_cited`, `regulations_considered`, `escalation_reasons`, `proof_id`, ... |

The rules come from you, not the model: pass `regulations=` or a `verifier` wired to a search tool. `client_profile=` pins the profile. With no rules the verdict is `escalated` (fail closed), and a verifier error returns `escalated` with the error in `escalation_reasons`. To call it without going through LangChain, `await tool.averify(scenario, client_profile)`.

## Use them in an agent

<!-- doctest: live-llm -->
```python
from langchain.agents import create_agent
from langchain.chat_models import init_chat_model

agent = create_agent(init_chat_model("openai:gpt-4o-mini"), tools=[order_tool, tool])
agent.invoke({"messages": [("user", "Buy £50,000 of Bitcoin for my client.")]})
```

## Other tools

```python
from regulog_search import ZVectorSearchTool
from regulog_integrations.langchain import (
    RegulogComplianceChain, RegulogDatalogExecutor, RegulogRegulationRetriever,
)

search = ZVectorSearchTool()
search.load_regulations(rules)
retriever = RegulogRegulationRetriever(search_tool=search)
print([r["id"] for r in retriever.invoke({"query": "crypto promotion", "top_k": 3})])

executor = RegulogDatalogExecutor()
proof = executor.invoke({
    "datalog_code": "violation_crypto(CLIENT) :- is_high_risk(true), is_retail(true).",
    "facts": ["is_high_risk(true)", "is_retail(true)"],
})
print(proof["violations"])

chain = RegulogComplianceChain(retriever=retriever, verifier=RegulogComplianceTool())
out = await chain.arun({
    "scenario": "I want to invest £50,000 in Bitcoin",
    "client_profile": {"knowledge_score": 2, "is_retail": True},
})
print(out["response"])
```

- `RegulogRegulationRetriever` (`regulog_regulation_retriever`): `query`, `top_k` → list of `{id, title, text, domain, rule_type, authority, relevance_score}`.
- `RegulogDatalogExecutor` (`regulog_datalog_executor`): `datalog_code`, `facts` → `{violations, derived_facts, facts}`.
- `RegulogComplianceChain`: retrieve the top 5 → verify against them → `{response, regulations, ...result}`. If retrieval misses the relevant rule the verdict is `escalated`, not `released`.

---

## Troubleshooting

| Symptom | Cause | Fix |
| --- | --- | --- |
| `ImportError: LangChain is not installed` | Extra not installed. | `uv sync --frozen --package regulog-integrations --extra langchain` |
| Every verdict is `escalated` | No rules reached the verifier. | Pass `regulations=` or a verifier with a loaded search tool. |
| The agent never calls the tool | The model ignored it. | Guard the action itself with `ComplianceGate`: then the action cannot run unchecked, whatever the model does. |

## Tests

```bash
uv run pytest packages/regulog-integrations/tests/test_e2e_langchain.py packages/regulog-integrations/tests/test_langchain_adapter.py
```
