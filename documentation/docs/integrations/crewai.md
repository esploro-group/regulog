# CrewAI

> regulog as CrewAI tools, a guard for your own action tools, and a ready-made `ComplianceCrew` whose agent verifies with regulog rather than with the model's judgement.

Tested with `crewai` 1.9.0 (locked) and 1.15.52 (newest): a real `Crew.kickoff()` driven by a scripted `crewai.BaseLLM` (CrewAI's own executor parses the turns, validates arguments and runs the tools; no API key). The model's own choices are not exercised. See the [compatibility matrix](index.md#compatibility).

---

## Install

From a regulog source checkout with [uv](https://docs.astral.sh/uv/) installed,
run this at the repository root (regulog is not on PyPI):

```bash
uv sync --frozen --package regulog-integrations --extra crewai
```

Run scripts with `uv run --no-sync python your_script.py`. Gates and verification
with supplied rules do not need retrieval. For the retrieval examples below, use:

```bash
uv sync --frozen --package regulog-integrations --extra crewai --extra search
```

The `search` extra installs `regulog-search` and its ML dependencies. A custom
`search_tool` can be supplied without it. See [installation options](../getting-started/installation.md).

Source: [`regulog_integrations/crewai.py`](https://github.com/esploro-group/regulog/blob/main/packages/regulog-integrations/src/regulog_integrations/crewai.py).

The snippets on this page run in order from the repo root (they are executed by `tests/test_docs.py`), except those marked as needing a live LLM.

---

## Guard an action tool

```python
import json
from crewai.tools import tool
from regulog_integrations.base import ComplianceGate

rules = json.load(open("examples/data/fca_sample_regulations.json"))
gate = ComplianceGate(regulations=rules, client_profile={"knowledge_score": 2, "is_retail": True})

def place_order(product: str, amount: int) -> str:
    """Place a buy order for the client."""
    return f"order placed: {product} x {amount}"

order_tool = tool("place_order")(
    gate.guard(place_order, describe=lambda product, amount: f"Buy £{amount:,} of {product}")
)
print(order_tool.run(product="Bitcoin", amount=50000))
```

The order is not placed; the agent's observation is the regulog verdict (`BLOCKED`, `[COBS_22_2_1R] ...`, `Proof ID: REGULOG-...`). An unknown product or a verifier error also stops it (`ESCALATED: ...`).

## Guard every tool with a hook

`RegulogToolCallHook` checks CrewAI tool calls before execution without
requiring each tool to be wrapped individually.

Use the existing `gate` from the example above and register the hook
for the duration of a crew run.

```python
from regulog_integrations.crewai import RegulogToolCallHook

def kickoff_with_checks(crew):
    with RegulogToolCallHook(gate=gate):
        return crew.kickoff()
```

The context manager registers the hook on entry and unregisters it on
exit, including when the crew raises an exception.

By default, the hook checks every tool. Pass `tools=["place_order"]` to
restrict checks to named tools. A custom `describe(tool_name, tool_input)`
callback can provide the scenario to verify. Without it, the hook uses
the `scenario` input if present, or the tool name and JSON arguments.

A pinned client profile takes precedence over any profile supplied in
the tool input.

For guarded calls, execution continues only when `compliant` is true
and the verdict is `released`. Blocked, escalated and refused verdicts
stop execution. Errors during verification or scenario construction
also block execution.

CrewAI shows a generic message when a hook blocks a tool call.
Inspect `gate.decisions` for the full verdict, reasons and proof ID
when available.

## The regulog tools

```python
from regulog_search import ZVectorSearchTool
from regulog_integrations.crewai import RegulogComplianceCrewTool, RegulogSearchCrewTool

check = RegulogComplianceCrewTool(regulations=rules)
result = check.run(scenario="I want to invest £50,000 in Bitcoin",
                   client_profile={"knowledge_score": 2, "is_retail": True})
print(result["verdict"], result["regulations_cited"], result["proof_id"])

search = ZVectorSearchTool()
search.load_regulations(rules)
print([r["id"] for r in RegulogSearchCrewTool(search_tool=search).run(query="crypto", top_k=3)])
```

| Tool | Name | Arguments | Returns |
| --- | --- | --- | --- |
| `RegulogComplianceCrewTool(verifier=None, regulations=None, client_profile=None)` | `regulog_compliance` | `scenario`, `client_profile` | the result dict (`compliant`, `verdict`, `violations` with `regulation_ids`, `proof_id`, ...) |
| `RegulogSearchCrewTool(search_tool=None)` | `regulog_regulation_search` | `query`, `top_k` | list of `{id, title, text, authority}` |

`regulations=` fixes the rule set; `client_profile=` pins the profile so the model cannot change it. The tool never raises: a verifier error returns `escalated`.

## `ComplianceCrew`

One agent with both regulog tools, and two tasks: search the regulations for `{scenario}`, then verify `{scenario}` for `{client_profile}` and report the verdict, the regulation IDs and the proof ID. It needs an LLM:

<!-- doctest: live-llm -->
```python
from crewai import LLM
from regulog_integrations.crewai import ComplianceCrew

crew = ComplianceCrew(regulations=rules, llm=LLM(model="gpt-4o-mini"))
result = crew.kickoff(inputs={
    "scenario": "I want to invest £50,000 in Bitcoin",
    "client_profile": {"knowledge_score": 2, "is_retail": True},
})
print(result)
```

`ComplianceCrew(search_tool=None, verifier=None, llm=None, regulations=None, verbose=False)`. Accessors: `crew.crew` (the `crewai.Crew`), `crew.compliance_agent.agent`, `crew.search_task.task`, `crew.verify_task.task`, `crew.tools`. `ComplianceAgent`, `RegulationSearchTask` and `ComplianceVerifyTask` are the parts, if you want to assemble your own crew.

For tests, pass a `crewai.BaseLLM` subclass that returns fixed turns as `llm=`; see `tests/test_e2e_crewai.py`.

---

## Troubleshooting

| Symptom | Cause | Fix |
| --- | --- | --- |
| `ImportError: CrewAI is not installed` | Extra not installed. | `uv sync --frozen --package regulog-integrations --extra crewai` |
| Constructing an agent asks for `OPENAI_API_KEY` | CrewAI resolves its default LLM when an agent is built without `llm=`. | Pass `llm=`. |
| The crew answers without calling `regulog_compliance` | The model ignored the tool. | Guard the action itself with `ComplianceGate`. |

## Tests

```bash
uv run pytest packages/regulog-integrations/tests/test_e2e_crewai.py packages/regulog-integrations/tests/test_crewai_adapter.py
```
