# Integrations Overview

[Run model-backed steps with a local server](local-models.md).

The regulog packages are not on PyPI. Obtain a source checkout and install
[uv](https://docs.astral.sh/uv/), then run the selected command below at the
repository root. The commands use the checkout's lockfile and create `.venv`.
Run scripts with `uv run --no-sync python your_script.py`.

Gates and verification with supplied rules do not need `regulog-search` or its
ML dependencies. Add `--extra search` to the same command for the bundled
retrieval tools and workflows, or supply your own `search_tool`.
See [installation options](../getting-started/installation.md) for separate environments.

regulog ships adapters for Python agent frameworks. Pick the framework you already use; regulog slots in as a tool, a graph node, a hook, or a guard around the action itself.

| Framework | Install | Adapter doc |
| --- | --- | --- |
| **Haystack** | `uv sync --frozen --package regulog-integrations --extra haystack` (Python 3.11+) | [Haystack →](haystack.md) |
| **LangChain** | `uv sync --frozen --package regulog-integrations --extra langchain` | [LangChain →](langchain.md) |
| **LangGraph** | `uv sync --frozen --package regulog-integrations --extra langgraph` | [LangGraph →](langgraph.md) |
| **CrewAI** | `uv sync --frozen --package regulog-integrations --extra crewai` | [CrewAI →](crewai.md) |
| **Microsoft Agent Framework** | `uv sync --frozen --package regulog-integrations --extra agent-framework` (Python 3.11+) | [Microsoft Agent Framework →](agent-framework.md) |
| **AutoGen** | `uv sync --frozen --package regulog-integrations --extra autogen` (Python 3.10+) | [AutoGen →](autogen.md) |
| **Claude Agent SDK** | `uv sync --frozen --package regulog-integrations --extra claude` (Python 3.10+) | [Claude Agent SDK →](claude-sdk.md) |
| **PydanticAI** | `uv sync --frozen --package regulog-integrations --extra pydantic-ai` (Python 3.10+) | [PydanticAI →](pydantic-ai.md) |
| **Google ADK** | `uv sync --frozen --package regulog-integrations --extra adk` (Python 3.11+) | [Google ADK →](adk.md) |
| **DSPy** | `uv sync --frozen --package regulog-integrations --extra dspy` (Python 3.10+) | [DSPy →](dspy.md) |

To use regulog *from* a coding agent such as Claude Code or Codex (ask it to check a draft, rather than wiring regulog into your own agent), see [Coding agents](agent-harnesses.md).

If you have no framework yet, you don't need one: use [`ComplianceVerifier`](../user-guide/compliance-verification.md) directly.

---

## Compatibility

Every adapter is tested end to end against the real framework package, with no API key: the framework's own agent loop, tool dispatch and argument validation run, and the model is the framework's own offline or scripted one. Each test shows that a non-compliant action is **blocked** (citing the rule and the proof ID), a compliant one is **released**, and an unknown product or a verifier error **fails closed**.

| Framework | Package and version tested | Hook used | Verified offline end to end | LLM step exercised | Status |
| --- | --- | --- | --- | --- | --- |
| LangChain | `langchain` 1.2.7 / `langchain-core` 1.2.7 (locked); 1.7.0 / 1.9.5 (newest) | Tool (`RegulogComplianceTool`, a `BaseTool`); action guard (`ComplianceGate` + `StructuredTool`) | Yes: `langchain.agents.create_agent` driven by `GenericFakeChatModel` | No: scripted tool calls | Verified |
| LangGraph | `langgraph` 1.0.7 (locked); 1.3.3 (newest) | Graph nodes (`build_compliance_graph`); action guard in the prebuilt `ToolNode` | Yes: compiled graphs, `invoke` and `ainvoke` | No: regulog's graph has no LLM node; the `ToolNode` graph uses a deterministic tool-calling node | Verified |
| CrewAI | `crewai` 1.9.0 (locked); 1.15.52 (newest) | Tools (`RegulogComplianceCrewTool`, `RegulogSearchCrewTool`); action guard (`ComplianceGate` + `crewai.tools.tool`) | Yes: `Crew.kickoff()` driven by a scripted `crewai.BaseLLM` | No: scripted ReAct turns | Verified |
| Microsoft Agent Framework | `agent-framework-core` 1.29.0 (pinned) | Function middleware for tool checks and agent middleware for approval records | Yes, `Agent.run()` with a scripted chat client | Scripted calls only | Verified offline on Python 3.12 |
| AutoGen | `autogen-agentchat` 0.7.5, `autogen-ext` 0.7.5 (locked and newest) | `FunctionTool`s on an `AssistantAgent`; action guard (`ComplianceGate` + `FunctionTool`) | Yes: `AssistantAgent.run()` driven by `ReplayChatCompletionClient` | No: replayed function calls | Verified (ported from the 0.2 API, [#22](https://github.com/esploro-group/regulog/issues/22)) |
| Claude Agent SDK | `claude-agent-sdk` 0.1.71 (locked); 0.2.195 (newest) | `PreToolUse` hook (`RegulogToolGuard`); in-process MCP server (`RegulogMcpServer`) | Partly: a real `ClaudeSDKClient` runs the hook and MCP server through the SDK's control protocol; a scripted transport plays the Claude Code CLI | No; the CLI applying the `deny` decision is not exercised either | Verified at the SDK boundary |
| PydanticAI | `pydantic-ai-slim` 2.83.0 (locked and newest) | Typed `Tool`s (`RegulogComplianceTool`, `RegulogRegulationRetriever`); action guard (`ComplianceGate` + agent tool); output validator (`RegulogOutputGuard`) | Yes: `Agent.run()` driven by `FunctionModel` | No: scripted tool calls and outputs | Verified |
| Google ADK | `google-adk` 2.17.1 (locked and newest) | Plugin `before_tool_callback` (`RegulogAdkPlugin`) | Yes: an `App` run by `InMemoryRunner` with a scripted `BaseLlm` | No: scripted tool calls | Verified |
| DSPy | `dspy` 3.5.1 (locked and newest) | Callback (`RegulogDSPyCallback`, records tool and LM calls as proof records); action guard (`guard_tool` + `ComplianceGate`) | Yes: `dspy.Tool` calls and a `dspy.Predict` run driven by `DummyLM` | No: scripted LM answers; LM text recorded only behind an opt-in flag | Verified (records only; DSPy swallows callback errors, so blocking lives in `guard_tool`) |

"Locked" is the version in `uv.lock` (Python 3.13); "newest" is the newest release on 2026-12-16, installed fresh with only that extra (Python 3.12). The CI workflow `integrations.yml` repeats both for each row on every push and weekly. Older versions inside each extra's range are not tested. PydanticAI was added on 2026-12-23 and tested against `pydantic-ai-slim` 2.83.0; Google ADK was added on 2026-12-28 and tested against `google-adk` 2.17.1; DSPy was added on 2026-12-31 and tested against `dspy` 3.5.1.

What these tests cannot show: how a live model chooses tools and phrases a verdict. In every row the model's turns are scripted.

---

## Tool or guard?

Every adapter offers regulog as a **tool** the model can call (it returns the verdict; the model decides what to do with it), and every framework can run a **guarded action**: wrap the function that acts with `ComplianceGate.guard`, and it only runs when regulog releases the call. A tool relies on the model calling it and obeying it. A guard does not: a non-compliant order is not placed whatever the model does.

```python
import json
from regulog_integrations.base import ComplianceGate

rules = json.load(open("examples/data/fca_sample_regulations.json"))
gate = ComplianceGate(regulations=rules, client_profile={"knowledge_score": 2, "is_retail": True})

@gate.guard(describe=lambda product, amount: f"Buy £{amount:,} of {product}")
def place_order(product: str, amount: int) -> str:
    """Place a buy order for the client."""
    return f"order placed: {product} x {amount}"

print(place_order("Bitcoin", 50000))  # not placed: BLOCKED, [COBS_22_2_1R], Proof ID
```

In the Claude Agent SDK the same check runs as a `PreToolUse` hook (`RegulogToolGuard`), which denies the tool call before the CLI runs it.
In Google ADK it runs as a plugin (`RegulogAdkPlugin`) on the app's `before_tool_callback`.
In PydanticAI, `RegulogOutputGuard` is the same check as an output validator: a final
recommendation the model returns without calling an action tool is still checked before
the run ends.

---

## Structured facts from a call (`facts_from`)

A tool call's arguments are often the facts a rule needs. `facts_from(tool_name, tool_input)` maps them to facts and passes them to `verify(..., facts=...)`, so they are not rendered as text and extracted again. Pass it to `ComplianceGate`, `gate.guard(...)` or `RegulogToolGuard`. Verifiers that do not accept `facts`, including the built-in `ComplianceVerifier`, ignore it. With `CarveoutVerifier` the facts are recorded with source `call`.

The order tool below uses the `us-market-access` pack (17 CFR 240.15c3-5; see [carveout rule packs](../carveout.md), which needs Python 3.10+). The deployment states which controls the firm has, and the hook states whether the route an order takes has price and size checks. `extractors=[]` turns text extraction off. The pack's rules are drafts with no legal review, and `require_approved=False` shows what the drafts say.

<!-- doctest: carveout -->
```python
from regulog_carveout import CarveoutVerifier
from regulog_integrations.base import ComplianceGate

FIRM_FACTS = {
    "bd.has_market_access": True,
    "bd.provides_access_to_others": False,
    "bd.only_exempt_routing": False,
    "bd.sec_exemptive_order": False,
    "controls.system_established": True,
    "controls.records_preserved": True,
    "controls.credit_capital_thresholds": True,
    "controls.pre_order_regulatory_checks": True,
    "controls.restricted_securities_block": True,
    "controls.access_restricted_to_authorized": True,
    "controls.surveillance_post_trade_reports": True,
    "controls.direct_exclusive_control": True,
    "controls.allocation_meets_d1": False,
    "controls.review_system": True,
    "controls.annual_review_documented": True,
    "controls.ceo_annual_certification": True,
}
CHECKED_VENUES = {"PRIMARY"}  # routes with price and size checks

def order_facts(tool_name, tool_input):
    return {"controls.erroneous_order_parameters": tool_input["venue"] in CHECKED_VENUES}

order_gate = ComplianceGate(
    verifier=CarveoutVerifier("us-market-access", facts=FIRM_FACTS,
                              extractors=[], require_approved=False),
    facts_from=order_facts,
)

@order_gate.guard
def place_order(instrument: str, side: str, quantity: int, venue: str) -> str:
    return f"order placed: {side} {quantity} {instrument} on {venue}"

print(place_order("ACME", "buy", 100, "PRIMARY"))  # order placed
print(place_order("ACME", "buy", 100, "LEGACY"))   # not placed: BLOCKED
supplied = order_gate.decisions[-1]["carveout"]["facts"]["supplied"]
print(supplied["controls.erroneous_order_parameters"]["source"])  # call
```

The hook receives the guarded function's arguments by parameter name, or the tool's input in `RegulogToolGuard`. If it raises or returns anything but a mapping, the call is escalated and does not run. A fact on which the hook and the verifier's own `facts` disagree is left unknown, which escalates.

---

## The result dict

Every adapter returns the same dict for a verification:

```json
{
  "compliant": false,
  "verdict": "blocked",
  "violations": [{"predicate": "violation_crypto", "args": ["CLIENT"],
                  "message": "Violation: violation_crypto(CLIENT)", "regulation_ids": ["COBS_22_2_1R"]}],
  "regulations_cited": ["COBS_22_2_1R"],
  "regulations_considered": ["PRIN_2A_4_1R", "...", "COBS_22_2_1R"],
  "regulations_retrieved": [],
  "escalation_required": false,
  "escalation_reasons": [],
  "engines_run": ["datalog"],
  "engines_consistent": null,
  "proof_id": "REGULOG-20261216-120102-1a2b3c"
}
```

Act only when `compliant` is `true`. `verdict` is `released`, `blocked` or `escalated` (no rule fired, but the rules cannot vouch for the request, so a person must review it). The adapters fail closed: a verifier or search error gives `escalated` with the error in `escalation_reasons` and `proof_id: null`. A client-profile field the agent leaves out takes a default and is listed in `profile_defaults`; if a rule that could fire depends on it (for example `knowledge_score` for a high-risk product), the verdict is `escalated`, not `released`.

---

## Backend evidence extensions

A backend result can expose `extensions()` returning a mapping of backend names
to JSON-serializable evidence blocks. The shared `result_payload` appends these
blocks under their own keys after the standard fields. An extension cannot
replace a standard field such as `compliant`, `verdict` or `proof_id`. The built-in
verifier has no extensions, so its payload and field order are unchanged.

For `CarveoutVerifier`, adapter result dicts also include `carveout`, even when
the verdict is `released`. Its `decision_id` identifies the decision,
`pack_digest` identifies the pack, and `facts` records the supplied, extracted,
conflicting and unknown facts (with summary counts). `findings` holds the cited
provisions. Read this block from the tool result, the LangGraph state's
`compliance_result`, or `ComplianceGate.decisions`; the short human-readable
verdict text is unchanged. Carveout packs are drafts with no legal review.

---

## Decision sink (`on_decision`)

Pass `on_decision(record)` to `ComplianceGate`, `gate.guard(...)`, or `RegulogToolGuard` to stream every decision to an audit store as it happens. The callback (sync or async) runs once per decision, after verification and before the guarded function or tool executes, with a proof record built by `make_proof_record` (or `regulog_carveout.proof.make_record` for carveout results). A per-guard `on_decision` overrides the gate's callback without firing twice.

```python
records = []
audited_gate = ComplianceGate(
    regulations=rules,
    client_profile={"knowledge_score": 4, "is_retail": True},
    on_decision=records.append,
)

@audited_gate.guard(describe=lambda product, amount: f"Buy £{amount:,} of {product}")
def place_audited_order(product: str, amount: int) -> str:
    return f"order placed: {product} x {amount}"

place_audited_order("a global equity index fund", 15000)
print(records[-1]["proof_id"], records[-1]["verdict"]["verdict"])
```

If `on_decision` raises, the gate fails closed: it escalates (`verdict="escalated"`, `compliant=False`) and blocks the call, and records that escalation on `ComplianceGate.decisions[-1]`. Because the sink was invoked with the original proof record before raising, that sink (or an external store that accepted an earlier step inside it) may hold a `released` record for a call that never ran.

---

## What no adapter does

- Call an LLM during verification: the verification path is deterministic.
- Own the regulation set: you pass the rules, or a `ZVectorSearchTool` / `ComplianceVerifier`.
- Cache results, authenticate, or rate-limit: those belong to the surrounding application.

---

## Tests

```bash
uv run pytest packages/regulog-integrations/tests          # all adapters, plus every snippet in these docs
uv run pytest packages/regulog-integrations/tests/test_e2e_crewai.py   # one framework
```

A framework's tests skip if its extra is not installed; CI installs each one and fails if its end-to-end tests skip.

---

## Adding a new adapter

See [Architecture → Extending regulog](../architecture/extending-regulog.md#1-add-a-framework-adapter).
