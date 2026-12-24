# AutoGen

> regulog as AutoGen `FunctionTool`s, a pre-configured `AssistantAgent`, and a guard for your own action tools. Targets the current `autogen-agentchat` API (0.4 and later).

Tested with `autogen-agentchat` 0.7.5 and `autogen-ext` 0.7.5 (locked and newest): a real `AssistantAgent.run()` driven by AutoGen's `ReplayChatCompletionClient` (replayed function calls, no API key). The model's own choices are not exercised. See the [compatibility matrix](index.md#compatibility).

The legacy 0.2 API (`from autogen import ConversableAgent`, `register_function`) is not supported: the `pyautogen` package now installs a shim with no `autogen` module ([#22](https://github.com/esploro-group/regulog/issues/22)). `register_compliance_tools` was removed with it; use `compliance_tools()`.

---

## Install

From a regulog source checkout with [uv](https://docs.astral.sh/uv/) installed,
run this at the repository root (regulog is not on PyPI):

```bash
uv sync --frozen --package regulog-integrations --extra autogen   # autogen-agentchat + autogen-ext, Python 3.10+
```

Run scripts with `uv run --no-sync python your_script.py`. Gates and verification
with supplied rules do not need retrieval. For the retrieval examples below, use:

```bash
uv sync --frozen --package regulog-integrations --extra autogen --extra search
```

The `search` extra installs `regulog-search` and its ML dependencies. A custom
`search_tool` can be supplied without it. See [installation options](../getting-started/installation.md).

Source: [`regulog_integrations/autogen.py`](https://github.com/esploro-group/regulog/blob/main/packages/regulog-integrations/src/regulog_integrations/autogen.py).

The snippets on this page run in order from the repo root (they are executed by `tests/test_docs.py`), except those marked as needing a live LLM.

---

## The regulog tools

```python
import json
from regulog_integrations.autogen import compliance_tools

rules = json.load(open("examples/data/fca_sample_regulations.json"))
search_regulations, verify_compliance, format_response = compliance_tools(regulations=rules)

from autogen_core import CancellationToken

result = await verify_compliance.run_json(
    {"scenario": "I want to invest £50,000 in Bitcoin",
     "client_profile": {"knowledge_score": 2, "is_retail": True}},
    CancellationToken(),
)
print(result["verdict"], result["regulations_cited"], result["proof_id"])
print(await format_response.run_json({"compliance_result": result}, CancellationToken()))
```

`compliance_tools(search_tool=None, verifier=None, regulations=None, client_profile=None)` returns three `FunctionTool`s:

| Tool | Arguments | Returns |
| --- | --- | --- |
| `search_regulations` | `query`, `top_k=5` | list of `{id, title, text, authority}` |
| `verify_compliance` | `scenario`, `client_profile` | the result dict (`compliant`, `verdict`, `violations` with `regulation_ids`, `proof_id`, ...); never raises |
| `format_response` | `compliance_result` | text with the verdict, cited regulation IDs and the proof ID |

`regulations=` fixes the rule set (otherwise the verifier uses `search_tool`); `client_profile=` pins the profile so the model cannot change it.

## Guard an action tool

```python
from autogen_core.tools import FunctionTool
from regulog_integrations.base import ComplianceGate

gate = ComplianceGate(regulations=rules, client_profile={"knowledge_score": 2, "is_retail": True})

def place_order(product: str, amount: int) -> str:
    """Place a buy order for the client."""
    return f"order placed: {product} x {amount}"

order_tool = FunctionTool(
    gate.guard(place_order, describe=lambda product, amount: f"Buy £{amount:,} of {product}"),
    description="Place a buy order for the client.",
)
print(await order_tool.run_json({"product": "Bitcoin", "amount": 50000}, CancellationToken()))
```

The order is not placed; the tool result is the regulog verdict (`BLOCKED`, `[COBS_22_2_1R] ...`, `Proof ID: REGULOG-...`). An unknown product or a verifier error also stops it.

## `RegulogComplianceAssistant`

An `AssistantAgent` with the regulog system message and the three tools. `model_client` is any AutoGen `ChatCompletionClient`; `tools=` adds your own (for example the guarded `order_tool`).

<!-- doctest: live-llm -->
```python
from autogen_ext.models.openai import OpenAIChatCompletionClient
from regulog_integrations.autogen import RegulogComplianceAssistant

assistant = RegulogComplianceAssistant(
    model_client=OpenAIChatCompletionClient(model="gpt-4o-mini"),
    regulations=rules,
    tools=[order_tool],
)
result = await assistant.agent.run(task="Buy £50,000 of Bitcoin for my retail client.")
print(result.messages[-1].content)
```

`RegulogComplianceAssistant(model_client, name="regulog_compliance_assistant", search_tool=None, verifier=None, regulations=None, client_profile=None, tools=None, **agent_kwargs)`; the agent is `.agent`. For tests, use `autogen_ext.models.replay.ReplayChatCompletionClient` as the model client; see `tests/test_e2e_autogen.py`.

---

## Troubleshooting

| Symptom | Cause | Fix |
| --- | --- | --- |
| `ImportError: AutoGen is not installed` | Extra not installed, or Python 3.9. | `uv sync --frozen --package regulog-integrations --extra autogen` on Python 3.10+. |
| `ModuleNotFoundError: No module named 'autogen'` in your own code | You are using the 0.2 API. | Move to `autogen_agentchat` (see above). |
| `ValueError: The model does not support function calling.` | The model client's `model_info` says no function calling. | Use a client and model with function calling. |

## Tests

```bash
uv run pytest packages/regulog-integrations/tests/test_e2e_autogen.py packages/regulog-integrations/tests/test_autogen_adapter.py
```
