# regulog-integrations

> Framework adapters for [regulog](https://github.com/esploro-group/regulog). Drop the verification kernel into LangChain, LangGraph, CrewAI, AutoGen, Microsoft Agent Framework, PydanticAI, Google ADK, Claude Agent SDK, and DSPy pipelines without rewriting your agent code.

`regulog-integrations` is the bridge layer of the regulog toolkit. It does not invent a new agent framework. It surfaces the regulog compliance verifier and regulation retriever as native primitives in whichever framework you already use.

Each adapter wraps the same components from [`regulog-core`](../regulog-core/) (the verifier) and [`regulog-search`](../regulog-search/) (optional regulation retrieval), so you get identical verdicts, citations and proof IDs whatever the host framework.

## Install

The regulog packages are not on PyPI. Install [uv](https://docs.astral.sh/uv/),
obtain a source checkout, and run one of these commands at its root. Python 3.12
is used by the adapter CI matrix; some extras require at least Python 3.10 or 3.11.
`--frozen` uses the versions in the checkout's `uv.lock`.

```bash
uv sync --frozen --package regulog-integrations --extra langchain
uv sync --frozen --package regulog-integrations --extra langgraph
uv sync --frozen --package regulog-integrations --extra crewai
uv sync --frozen --package regulog-integrations --extra autogen
uv sync --frozen --package regulog-integrations --extra claude
uv sync --frozen --package regulog-integrations --extra pydantic-ai
uv sync --frozen --package regulog-integrations --extra agent-framework
uv sync --frozen --package regulog-integrations --extra adk
uv sync --frozen --package regulog-integrations --extra all
```

Run scripts with `uv run --no-sync python your_script.py` to keep the selected
extras. Gates and verification with supplied rules require only `regulog-core`,
Pydantic and structlog plus your framework. In particular, the PydanticAI extra
does not install torch, transformers or spaCy.

Retrieval is separate, including when `--extra all` selects every framework.
For `ZVectorSearchTool`, the bundled retrieval tools, graphs, crews and tool
collections, add `--extra search` to the same command, for example:

```bash
uv sync --frozen --package regulog-integrations --extra pydantic-ai --extra search
```

This installs `regulog-search` and its ML dependencies. Passing your own
`search_tool` also works without that extra. The retrieval snippets below need
`search`; action gates and standalone verification tools do not.

The repository root is a workspace, not an installable package. Installing only
the integrations subdirectory with pip cannot resolve the unpublished sibling
`regulog-core`. To use a separate environment, install both local directories
explicitly; see the [installation guide](../../documentation/docs/getting-started/installation.md).

## Compatibility

Adapter result dicts also preserve backend evidence from `extensions()` under
the backend's own key, without replacing standard verdict fields. Carveout results
include `carveout.decision_id`, `carveout.pack_digest` and `carveout.facts` even
when released. The built-in verifier's payload and field order are unchanged.
See [backend evidence extensions](../../documentation/docs/integrations/index.md#backend-evidence-extensions).

Every adapter is tested end to end against the real framework package, with no API key: the
framework's own agent loop, tool dispatch and argument validation run, and the model is the
framework's own offline or scripted one. Each test shows that a non-compliant action is
**blocked** (citing the rule and the proof ID), a compliant one is **released**, and an unknown
product or a verifier error **fails closed**.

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

"Locked" is the version in `uv.lock`, tested on Python 3.13. "Newest" is the newest release on
2026-12-16, installed fresh with only that extra and tested on Python 3.12. The
[Integrations workflow](../../.github/workflows/integrations.yml) repeats both for each row, with
that framework plus retrieval installed, on every push and weekly. Older versions inside each extra's range are
not tested. The tests are `tests/test_e2e_<framework>.py`, and `tests/test_docs.py` runs every
Python snippet in this README and in the integration docs. PydanticAI was added on 2026-12-23
and tested against `pydantic-ai-slim` 2.83.0; Google ADK was added on 2026-12-28 and tested
against `google-adk` 2.17.1.

What these tests cannot show: how a live model chooses tools and phrases a verdict. In every row the
model's turns are scripted, so what is verified is everything regulog and the framework do with a
tool call, not whether a given model makes one.

## Guard an action

Wrap the function that acts (places an order, sends a promotion, makes a recommendation) with a
`ComplianceGate`. It only runs when regulog releases the call; otherwise it returns the verdict,
citing the rule and the proof ID, so the agent sees why. An error while checking blocks the action.

```python
import json
from regulog_integrations.base import ComplianceGate

rules = json.load(open("examples/data/fca_sample_regulations.json"))  # run from the repo root
gate = ComplianceGate(regulations=rules, client_profile={"knowledge_score": 2, "is_retail": True})

@gate.guard(describe=lambda product, amount: f"Buy £{amount:,} of {product} for the client")
def place_order(product: str, amount: int) -> str:
    """Place a buy order for the client."""
    return f"order placed: {product} x {amount}"

print(place_order("Bitcoin", 50_000))
```

```text
Action 'place_order' was not run.
BLOCKED: regulog found a violation.
  - [COBS_22_2_1R] Violation: violation_crypto(CLIENT)
Proof ID: REGULOG-20261216-120102-1a2b3c
```

`client_profile` on the gate pins the profile, so the model cannot change it. The wrapped function
keeps its name, docstring and signature, so each framework builds its usual tool schema from it.
Every check is recorded in `gate.decisions`.

## Quick start

The snippets below continue from the one above (`rules`, `gate`, `place_order`).

### LangChain

```python
from langchain_core.tools import StructuredTool
from regulog_integrations.langchain import RegulogComplianceTool

order_tool = StructuredTool.from_function(place_order)  # the guarded action
check_tool = RegulogComplianceTool(regulations=rules)   # the verdict, as a tool

result = check_tool.invoke({
    "scenario": "Buy £50,000 of Bitcoin",
    "client_profile": {"knowledge_score": 2, "is_retail": True},
})
print(result["verdict"], result["regulations_cited"], result["proof_id"])
# Give both to an agent: langchain.agents.create_agent(model, tools=[order_tool, check_tool])
```

### LangGraph

```python
from regulog_search import ZVectorSearchTool
from regulog_integrations.langgraph import build_compliance_graph

search = ZVectorSearchTool()
search.load_regulations(rules)
graph = build_compliance_graph(search_tool=search)
final = await graph.ainvoke({
    "user_input": "I want to invest £50,000 in Bitcoin",
    "client_profile": {"knowledge_score": 2, "is_retail": True},
    "regulations": [],
    "compliance_result": {},
    "response": "",
})
print(final["response"])
```

### CrewAI

```python
from crewai.tools import tool
from regulog_integrations.crewai import RegulogComplianceCrewTool

crew_order_tool = tool("place_order")(place_order)       # the guarded action
crew_check_tool = RegulogComplianceCrewTool(regulations=rules)
print(crew_check_tool.run(scenario="Buy £50,000 of Bitcoin",
                          client_profile={"knowledge_score": 2, "is_retail": True})["verdict"])
```

`ComplianceCrew` is a ready-made crew with both regulog tools; it needs an LLM:

<!-- doctest: live-llm -->
```python
from crewai import LLM
from regulog_integrations.crewai import ComplianceCrew

crew = ComplianceCrew(regulations=rules, llm=LLM(model="gpt-4o-mini"))
print(crew.kickoff(inputs={"scenario": "Buy £50,000 of Bitcoin",
                           "client_profile": {"knowledge_score": 2, "is_retail": True}}))
```

### Microsoft Agent Framework

Pass `regulog_middleware(gate, describe)` to `Agent` to check tool calls and
record both approvals and rejections. See the [offline example](../../documentation/docs/integrations/agent-framework.md).

### DSPy

`RegulogDSPyCallback` records every tool call and LM call as a regulog proof record
(set it with `dspy.configure(callbacks=[...])`). Callbacks cannot block in DSPy, so
pass a tool to `guard_tool(gate, tool)` to keep refused calls from running.
See the [offline example](../../documentation/docs/integrations/dspy.md).

### AutoGen

```python
from autogen_core.tools import FunctionTool
from regulog_integrations.autogen import RegulogComplianceAssistant, compliance_tools

tools = compliance_tools(regulations=rules)  # search_regulations, verify_compliance, format_response
autogen_order_tool = FunctionTool(place_order, description="Place a buy order for the client.")
```

<!-- doctest: live-llm -->
```python
from autogen_ext.models.openai import OpenAIChatCompletionClient

assistant = RegulogComplianceAssistant(
    model_client=OpenAIChatCompletionClient(model="gpt-4o-mini"),
    regulations=rules,
    tools=[autogen_order_tool],
)
print(await assistant.agent.run(task="Buy £50,000 of Bitcoin for my retail client."))
```

### Claude Agent SDK

```python
from regulog_integrations.claude_sdk import RegulogAgentOptions, RegulogMcpServer, RegulogToolGuard

server = RegulogMcpServer(regulations=rules)  # tools: mcp__regulog__compliance_verify, ...
guard = RegulogToolGuard(  # denies a matching tool call unless regulog releases it
    gate=gate,
    matcher="mcp__broker__place_order",
    describe=lambda tool_name, args: f"Buy £{args['amount']:,} of {args['product']} for the client",
)
options = RegulogAgentOptions(mcp_server=server, guard=guard).to_sdk_options()
```

<!-- doctest: live-llm -->
```python
from claude_agent_sdk import query

async for message in query(prompt="Can my client put £50,000 into Bitcoin?", options=options):
    print(message)
```

### PydanticAI

```python
from regulog_integrations.pydantic_ai import RegulogComplianceTool

pydantic_check = RegulogComplianceTool(regulations=rules)
print((await pydantic_check(
    scenario="Buy £50,000 of Bitcoin",
    client_profile={"knowledge_score": 2, "is_retail": True},
))["verdict"])
print(pydantic_check.as_tool().name)
```

### Google ADK

Pass `RegulogAdkPlugin(gate, describe)` first in `App(plugins=[...])` to check each tool call
before it runs. See the [offline example](../../documentation/docs/integrations/adk.md).

## What's in scope vs out of scope

**In scope (`regulog-integrations`):**
- `regulog_integrations.base`: `ComplianceGate`, `ComplianceBlocked`, `verify_payload`, `format_verdict`, and the `BaseRegulogTool`, `BaseRegulogAgent`, `FrameworkAdapter` ABCs.
- `regulog_integrations.langchain`: `RegulogComplianceTool`, `RegulogRegulationRetriever`, `RegulogDatalogExecutor`, `RegulogComplianceChain`.
- `regulog_integrations.langgraph`: `ComplianceGraphBuilder`, `ComplianceState`, `build_compliance_graph`.
- `regulog_integrations.crewai`: `RegulogComplianceCrewTool`, `RegulogSearchCrewTool`, `ComplianceAgent`, `RegulationSearchTask`, `ComplianceVerifyTask`, `ComplianceCrew`.
- `regulog_integrations.autogen`: `compliance_tools`, `RegulogComplianceAssistant`.
- `regulog_integrations.pydantic_ai`: `RegulogComplianceTool`, `RegulogRegulationRetriever`, `RegulogOutputGuard`, `compliance_tools`.
- `regulog_integrations.adk`: `RegulogAdkPlugin`.
- `regulog_integrations.claude_sdk`: `RegulogMcpServer`, `RegulogToolGuard`, `regulog_tool`.
- `regulog_integrations.agent_sdk_config`: `RegulogAgentOptions` for the Claude Agent SDK.

**Out of scope**: install the relevant sibling package:
- Verification kernel (`ComplianceVerifier`, proof types) → [`regulog-core`](../regulog-core/)
- Two-level regulation search → [`regulog-search`](../regulog-search/)
- Soufflé / Squirrel concrete engines → `regulog-runtime`
- LLM-driven rule synthesis → `regulog-llm`
- PDF ingestion + agent pipeline → `regulog-pipeline`
- Production HTTP service → `regulog-server`
- Unified CLI → `regulog-cli`

## License

Dual-licensed under MIT or Apache 2.0, your choice.
