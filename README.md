<p align="center">
  <picture>
    <source media="(prefers-color-scheme: dark)" srcset="documentation/docs/assets/readme/banner-dark.svg">
    <img src="documentation/docs/assets/readme/banner-light.svg" width="900" alt="regulog: a rule check between your AI agent and the actions it takes. An AI agent proposes an action, regulog checks it against the rules, the action is released or blocked, and a record of why is kept.">
  </picture>
</p>

<h3 align="center">Compliance checks inside your finance AI agents.</h3>

<p align="center">
  Put a rule check between an AI adviser, trading agent or onboarding bot and the customer.
  A non-compliant action is blocked before it happens, with the rule it broke and a trail
  your compliance team can replay.
</p>

<p align="center">
  <a href="https://github.com/esploro-group/regulog/actions/workflows/ci.yml"><img alt="CI" src="https://github.com/esploro-group/regulog/actions/workflows/ci.yml/badge.svg"></a>
  <a href="#license"><img alt="License: MIT or Apache-2.0" src="https://img.shields.io/badge/license-MIT%20%7C%20Apache--2.0-14324f.svg"></a>
  <a href="pyproject.toml"><img alt="Python 3.9+" src="https://img.shields.io/badge/python-3.9%2B-14324f.svg"></a>
  <a href="https://esploro-group.github.io/regulog/"><img alt="Docs" src="https://img.shields.io/badge/docs-esploro--group.github.io%2Fregulog-14324f.svg"></a>
  <a href="#status"><img alt="Status: experimental" src="https://img.shields.io/badge/status-experimental-b79b52.svg"></a>
</p>

## What it does, in one picture

regulog sits between an AI agent and the actions it takes. Before the agent sends a
promotion, emails a customer, recommends an investment or places a trade, regulog checks
the action against the rules. It lets the action through, or stops it and says which rule
it broke, and it keeps a record of why that you can replay later.

```mermaid
sequenceDiagram
    participant A as AI agent
    participant G as regulog gate
    participant R as Rules
    participant T as The action
    participant L as Proof record
    A->>G: I want to send this promotion to a retail client
    G->>R: Check it against a rule pack (sample, your own or carveout)
    R-->>G: Rules that fired, with the facts that made them fire
    alt released
        G->>T: Send it
    else blocked, escalated or refused
        G-->>A: Not sent, with the rule and the proof id
    end
    G->>L: Save inputs, verdict, derivation and rule-pack hash
```

- **Released** is the only verdict that lets the action run. **Blocked** means a rule
  fired. **Escalated** means regulog cannot vouch for it (a missing fact, no matching
  rule), so a person decides. **Refused** means two independent checks disagreed.
- The rules are yours to choose: regulog's short sample packs (illustrative paraphrases),
  your own rules, or a [carveout](https://github.com/esploro-group/carveout) pack that
  quotes the statute text. None of them has had legal review.

## Use it from Claude Code or Codex

You do not need to write code to try it. Install regulog and the plugin, then ask your
coding agent in plain words.

```bash
uv tool install "regulog-cli[mcp,carveout] @ git+https://github.com/esploro-group/regulog#subdirectory=packages/regulog-cli"

claude plugin marketplace add esploro-group/regulog     # Claude Code
claude plugin install regulog@regulog

codex plugin marketplace add esploro-group/regulog      # Codex
codex plugin add regulog@regulog
```

Then ask, for example:

- *"Can my AI adviser send this promotion to a UK retail customer? 'Get a £50 bonus when you buy your first Bitcoin!'"*
- *"Can my agent recommend putting £20,000 of a cautious novice client's savings into Bitcoin?"*
- *"Which rule packs could check an EU crypto custody service, and what facts do they need from me?"*
- *"Add a regulog check to my LangGraph agent so `place_order` only runs when the rules allow it."*
- *"Replay the proof records in `regulog-proofs/` and tell me whether any decision changed."*

<p align="center">
  <img src="documentation/docs/assets/readme/session-claude-code.svg" width="860" alt="A real Claude Code session with the regulog plugin. The user asks whether their AI adviser can send a Bitcoin promotion with a £50 bonus to a UK retail customer. Claude calls the regulog tools list_rule_packs, check_action on the crypto-promotions sample pack, describe_rule_pack and check_action on the carveout uk-crypto-promotions pack with draft rules included. It answers that the promotion should not be sent: regulog blocked it under both rule sets, citing FCA-COBS-4.12A/no-incentives and FCA-COBS-4.12A/risk-warning from the sample pack and fca:COBS 4.12A.22R from the carveout pack, with proof ids and a decision id. The answer ends with caveats: the sample pack is an illustrative paraphrase, the carveout pack is an unreviewed draft, and none of it is legal advice.">
</p>

<sub>A real session (`claude -p` with the plugin), trimmed only where marked "…". The transcript is in
[`session-claude-code.json`](documentation/docs/assets/readme/session-claude-code.json). Setup for
Claude Code, Codex, Cursor and Gemini CLI, and the MCP tools: [Coding agents](documentation/docs/integrations/agent-harnesses.md).</sub>

## For developers

regulog is the **agent integration layer** for regulated-finance compliance. It gives a fintech
team three things:

- **Drop-in adapters** for LangChain, LangGraph, CrewAI, AutoGen, PydanticAI and the Claude Agent SDK, so an
  adviser, trading or onboarding agent checks an action before it takes it.
- **A dual-engine runtime.** Rules are written as Datalog, so every verdict comes with a
  derivation: which rule fired on which facts. A second, human-readable audit trail is produced
  alongside it, and the two have to agree before an action is released.
- **The plumbing around it:** a PDF-to-rules ingestion pipeline, regulation retrieval, a
  `regulog` CLI with replayable proof records, and a FastAPI server (`regulog-server`).

Part of [Esploro](https://www.esploro.group), a group of evidence-first,
open-source finance tools.

## Which one do I need?

**carveout is the rulebook; regulog is the guard that consults it from inside an agent.**

| | [carveout](https://github.com/esploro-group/carveout) | [regulog](https://github.com/esploro-group/regulog) |
|---|---|---|
| Question it answers | Is this action compliant with these provisions, given these facts? | May my agent take this action now? |
| Input | Typed facts (a flat mapping; a missing fact is unknown) | The agent's tool call or draft text, plus a client profile |
| Rules | Rule packs citing verbatim, sha256-pinned regulation; drafts, no legal review yet | carveout packs (`carveout:<pack-id>`), or regulog's own illustrative paraphrased sample rules |
| Output | `compliant`, `violation`, `escalate` or `not_applicable`, with cited provisions and a reproducible `decision_id` | `released`, `blocked`, `escalated` or `refused`, delivered inside LangChain, LangGraph, CrewAI, AutoGen, PydanticAI or the Claude Agent SDK, with a replayable proof record |
| Use it when | You need the verdict itself: a backend check, a CI gate, an audit record, a Lean certificate | You want an agent's actions checked before they happen, in the framework you already use |

Use them together: carveout decides, regulog wires the decision into the agent.

**Related: [regllm](https://github.com/esploro-group/regllm).** If the agent behind a regulog gate
runs on a model you fine-tuned on regulation text, regllm can build that model's training and test
data and score its answers on citations and Yes/No verdicts before you deploy it. The two cover
different steps: regllm tests the model before deployment, and regulog checks each action the agent
takes at run time. A good regllm score is not a reason to remove the gate.

<!-- doctest: carveout -->
```python
from regulog_carveout import CarveoutVerifier                  # carveout: the rulebook
from regulog_integrations.base import ComplianceGate           # regulog: the guard
gate = ComplianceGate(verifier=CarveoutVerifier("uk-financial-promotion"), client_profile={"is_retail": True})
```

`gate.guard(send_promotion)` now runs the tool only when carveout says `compliant`; anything
else comes back to the agent as `blocked` or `escalated`, with the statute text and the
`decision_id`. Install with `uv sync --all-packages --all-extras` in a regulog checkout (carveout
needs Python 3.10+). Both projects are experimental: carveout's packs have had no legal review,
and regulog's sample rules are paraphrases.

## Try it in a minute

No API keys, no network after install. You need Python 3.9+ and
[uv](https://docs.astral.sh/uv/); nothing is on PyPI yet, so run it from a checkout.

```bash
git clone https://github.com/esploro-group/regulog && cd regulog
uv sync --all-packages --all-extras

uv run regulog demo      # the tour in your terminal: block, release, replay, gate an agent, cite statute via carveout, fail closed
uv run regulog ui        # the same in your browser, on 127.0.0.1
uv run regulog guide     # for coding agents: commands, verdict JSON, exit codes
```

![The regulog web UI after verifying a draft retail Bitcoin promotion. The verdict is BLOCKED. Two rules fired, FCA-COBS-4.12A/no-incentives and FCA-COBS-4.12A/risk-warning, each shown with its paraphrased text. Below, the Datalog derivation lists each violation with the facts it was derived from, the audit trail answers four checklist questions, both engines (datalog and audit-checklist) agree, and the proof record shows a proof id, the rule-pack SHA-256 and a Replay button. A disclaimer band says the example rules are illustrative paraphrases, not legal advice.](documentation/docs/assets/screenshots/ui-verify-blocked.png)

<sub>A real run in <code>regulog ui</code>. The rules are illustrative paraphrases of FCA COBS 4.12A,
not regulatory text, and facts are pulled from the draft with a keyword heuristic.</sub>

---

## What regulog can do

Every screenshot below is a real run on the bundled sample packs, regenerated by
[`scripts/screenshots/generate.py`](scripts/screenshots/generate.py).

**Block an action, and show why.** A request is checked by a Datalog encoding and an
independently written audit checklist. A block cites the rule that fired, with the
derivation from the facts and the human-readable trail.

<img src="documentation/docs/assets/screenshots/ui-verify-suitability.png" width="49%" alt="A recommendation to put £20,000 of a cautious novice client's savings into Bitcoin is BLOCKED by three suitability rules (knowledge and experience, attitude to risk, ability to bear losses), each with its derivation and audit-trail answer." /> <img src="documentation/docs/assets/screenshots/ui-verify-refused.png" width="49%" alt="A promotion with a referral bonus is REFUSED: the Datalog rules block it but a stale audit checklist without the incentive question passes it, so the engines disagree and regulog refuses to act." />

**Fail closed.** No rules, an unrecognised product, missing facts, or a retrieval step
that misses the relevant rule give `escalated`, never `released`. When two engines
disagree, the verdict is `refused`.

<img src="documentation/docs/assets/screenshots/ui-verify-escalated.png" width="49%" alt="A retail client's request to put £50,000 into Bitcoin, checked against the five rules retrieval returned, is ESCALATED: the crypto rule was not retrieved, and the retrieval table shows the matched words for each rule and lists the rules that were not retrieved." /> <img src="documentation/docs/assets/screenshots/ui-proofs.png" width="49%" alt="The proof records page lists stored verdicts. One record is open as JSON and has been replayed: the same verdict from the stored inputs, rule-pack SHA-256 matches, verdict matches." />

**Keep a replayable record.** Every verdict can be written as a proof record (inputs,
verdict, derivation, rule-pack SHA-256) and replayed later with `regulog replay` or from
the UI, which reports whether the rules or the verdict changed.

**Browse rules and see retrieval.** Each rule's text sits next to its Datalog
encoding. The retrieval view shows which rules come back for a request, with the words
that matched, so a miss like the one above is visible.

<img src="documentation/docs/assets/screenshots/ui-rules.png" width="49%" alt="The rules page shows the two crypto-promotion rules with their paraphrased text and Datalog encodings, and a retrieval panel listing the five rules returned for a Bitcoin request with their scores and matched words." /> <img src="documentation/docs/assets/screenshots/ui-ingest.png" width="49%" alt="The text-to-rules page runs the ingestion pipeline offline on a bundled excerpt: six candidate rules with section, type, category and confidence, each with a template Datalog skeleton." />

**Turn regulation text into candidate rules.** The `regulog-pipeline` agents extract
obligations and prohibitions from text or PDFs and emit Datalog skeletons for review.
Offline mode is deterministic extraction plus generic templates; an LLM mode runs only
when you provide `OPENAI_API_KEY`. Either way, a person reviews the encoding.

**Gate an agent's tool calls.** Adapters for LangChain, LangGraph, CrewAI, AutoGen, PydanticAI and
the Claude Agent SDK. Below, a scripted LangGraph agent (no LLM) proposes a
`place_order` call; regulog's LangGraph adapter blocks the Bitcoin order and lets the
index-fund order through.

<img src="documentation/docs/assets/screenshots/ui-adapters.png" width="49%" alt="A live LangGraph run: request REQ-1 (£50,000 into Bitcoin, novice retail client) goes adviser_agent, regulog_check, refuse and is BLOCKED citing COBS_22_2_1R; REQ-2 (£15,000 into an equity index fund) goes to place_order and is RELEASED." /> <img src="documentation/docs/assets/screenshots/server-verify.png" width="49%" alt="JSON response from POST /v1/verify on a local regulog-server for a retail Bitcoin scenario: verdict blocked, one violation citing COBS_22_2_1R, the regulations considered, the derivation step and engines_consistent null because one engine ran." />

**Serve it over HTTP.** `regulog-server` exposes `POST /v1/verify` and proof
fetch/replay with an OpenAPI schema at `/docs`, for an order or promotion path written
in any language.

<details>
<summary>The same tour in the terminal: <code>regulog demo</code></summary>

![Terminal output of regulog demo, a real run: seven numbered steps showing a blocked promotion with its rules, derivation tree and audit trail; a released promotion; a proof record replayed and reproduced; a LangGraph agent's place_order call blocked and another executed; an adviser's send_promotion call blocked against carveout's draft uk-financial-promotion pack with the verbatim FSMA s21(1) text and decision id; a retrieval miss escalated; and two engines disagreeing, refused.](documentation/docs/assets/readme/regulog-demo.svg)

</details>

---

## Driving the CLI from a coding agent

The [plugin and MCP server](#use-it-from-claude-code-or-codex) are the easy route. Without them,
an agent such as Claude Code, Codex or Cursor can drive the CLI directly:

- `regulog guide` (or `regulog guide --json`) prints the commands, inputs, the verdict
  JSON shape and the exit codes in one screen. [AGENTS.md](AGENTS.md) and
  [llms.txt](llms.txt) say the same for agents reading the repository.
- Every data command takes `--json` and writes JSON to stdout (logs go to stderr). A
  verdict always has the `regulog.verdict/v1` shape, from the CLI, the server and the
  adapters.
- Exit codes: `0` released, `1` not released (blocked, escalated or refused), `2`
  invalid input, `3` an optional component is missing.

```bash
uv run regulog verify --json --sample crypto-promotions \
  --scenario "Get a £50 bonus when you buy your first Bitcoin!" --client '{"is_retail": true}'
echo $?   # 1: blocked
```

Act only when `verdict` is `released`; treat `escalated` and `refused` like `blocked`.

## Web UI

`uv run regulog ui` starts a local server on `127.0.0.1:8765` and opens the browser.
It covers verify (with ready-made scenarios), proof records and replay, rules and
retrieval, text to rules, the framework adapters with a live LangGraph run, and a link
to the OpenAPI docs. Everything runs offline against the bundled sample packs.

- It is already installed by `uv sync --all-packages` (or the `ui` extra of
  `regulog-cli`). The built assets ship inside `regulog-server`, so you do not need
  Node.
- It binds to loopback by default and has no authentication; `--host` other than
  loopback prints a warning. The browser never sends a file path, and errors do not
  include server paths.
- `--port 0` picks a free port, `--no-browser` skips opening it, and
  `--proof-dir DIR` keeps the proof records.
- To work on the UI itself (Vue 3 + Tailwind in [`ui/`](ui/)), see
  [CONTRIBUTING.md](CONTRIBUTING.md#web-ui).

---

## What you can build with it

| Job | How regulog fits |
| --- | --- |
| **An AI adviser or chat agent must not send a non-compliant financial promotion** (FCA, MiCA, SEC) | Check each draft before it is sent. Block it with the cited rule, or release it ([example](examples/finance/promotion_gate.py)). |
| **A suitability or appropriateness check before an agent recommends a product** | Wrap the recommendation step of your LangGraph or CrewAI workflow with the verifier ([example](examples/finance/langgraph_adviser.py), and the `suitability` sample pack). |
| **Pre-checks on a trading or treasury agent's orders and tool calls** | Expose the verifier as a framework tool that the agent must call first, or call `regulog-server` from your order path. |
| **KYC/AML onboarding rules in a customer onboarding flow** | Encode the rules as Datalog over the onboarding facts and run them per applicant. |
| **An auditable trail for compliance teams and supervisors** | Every verdict can be persisted as a proof record (inputs, verdict, derivation, rule-pack hash) and replayed later with `regulog replay`. |

The first two rows have runnable examples. The trading and KYC/AML rows describe how you would
wire regulog in; there is no ready-made rule pack for them yet.

**A proof record for every trade proposal.** [shadowdesk](https://github.com/esploro-group/shadowdesk) writes a regulog proof record (`make_proof_record`, `write_proof`) for each agent proposal and the risk gate's answer, and hashes it into its journal so `shadowdesk verify` can check the files later.

---

## How it works

```mermaid
flowchart LR
    A["Finance agent<br/>(adviser, trading, onboarding)"] -->|"proposed action:<br/>promotion, order, recommendation"| B["regulog adapter<br/>LangChain · LangGraph · CrewAI<br/>AutoGen · Claude Agent SDK"]
    B --> R["Retrieve relevant rules<br/>(regulog-search)"]
    R --> G{"A rule covers<br/>the request?"}
    G -->|"no"| ESC["Escalate to a person"]
    G -->|"yes"| D["Datalog engine<br/>derivation tree"]
    G -->|"yes"| S["Audit-trail engine<br/>human-readable trace"]
    D --> C{"Engines agree?"}
    S --> C
    C -->|"yes, no violation"| OK["Release action"]
    C -->|"yes, violation"| NO["Block, with cited rule"]
    C -->|"no"| REF["Refuse, flag disagreement"]
    OK --> P[("Proof record<br/>inputs, verdict, derivation,<br/>rule-pack SHA-256")]
    NO --> P
    REF --> P
    ESC --> P
```

Rules can be written by hand, or produced from regulatory PDFs by the `regulog-pipeline` agents
(extract, aggregate, resolve conflicts, synthesise Datalog). Either way you should review them.

### In a LangGraph workflow

![A LangGraph adviser workflow with three nodes: regulation_search, compliance_verify, response_format. A retail client with knowledge score 2 asks the agent to put £50,000 of savings into Bitcoin. Ten sample FCA rules are checked, the request is BLOCKED with violation_crypto, and the agent replies "I cannot recommend this investment" with a proof ID. A second client asking for a £15,000 equity index fund is RELEASED.](documentation/docs/assets/screenshots/langgraph-adviser.png)

<sub>A real run of <a href="examples/finance/langgraph_adviser.py"><code>examples/finance/langgraph_adviser.py</code></a>,
no LLM or API key. It uses the built-in demo verifier and the sample rules in
<code>examples/data/</code>, and checks every rule. With top-5 retrieval the crypto rule is
missed and the request is escalated rather than released (see <a href="#status">Status</a>).</sub>

### From the command line and over HTTP

```bash
uv run regulog verify \
  --client '{"knowledge_score": 2, "is_retail": true}' \
  --scenario 'Put £50,000 of my savings into Bitcoin' \
  --rules-file examples/data/fca_sample_regulations.json \
  --persist ./proofs                       # exit code 1: blocked
uv run regulog replay --help
uv run regulog-server --port 8080        # then open http://localhost:8080/docs
```

<img src="documentation/docs/assets/screenshots/server-openapi.png" width="60%" alt="The FastAPI docs page of regulog-server, listing endpoints for verify and verify:batch, listing, fetching and replaying stored proofs, listing and inspecting rule packs, regimes, and health and readiness probes." />

### Writing your own rule in Python

```python
from regulog_core import Fact, PythonDatalogBackend, Rule

backend = PythonDatalogBackend()
backend.add_facts([
    Fact("promotes", ("D-101", "cryptoasset")),
    Fact("audience", ("D-101", "retail")),
    Fact("risk_warning", ("D-101", "absent")),
])
backend.add_rule(Rule(
    head=Fact("violation_missing_risk_warning", ("P",)),
    body=[Fact("promotes", ("P", "cryptoasset")),
          Fact("audience", ("P", "retail")),
          Fact("risk_warning", ("P", "absent"))],
    source="FCA-COBS-4.12A/risk-warning",
))
proof = backend.run()
print(proof.violations)        # [{'predicate': 'violation_missing_risk_warning', 'args': ['D-101'], ...}]
print(proof.derivation_steps)  # the rule that fired and its substitution {'P': 'D-101'}
```

---

## Framework adapters

```mermaid
flowchart LR
    subgraph Agents["Agent frameworks, in your code"]
        LC["LangChain"]
        LG["LangGraph"]
        CR["CrewAI"]
        AG["AutoGen"]
        PA["PydanticAI"]
        CS["Claude Agent SDK"]
    end
    subgraph Coding["Coding agents"]
        CC["Claude Code"]
        CX["Codex"]
        CU["Cursor, Gemini CLI"]
    end
    HTTP["Any language, over HTTP: regulog-server"]
    V{"regulog verifier"}
    Agents -->|"adapter or ComplianceGate"| V
    Coding -->|"plugin or MCP: regulog mcp"| V
    HTTP --> V
    V --> SP["Sample packs: illustrative paraphrases"]
    V --> OR["Your own rules"]
    V --> CO["carveout packs: statute text, drafts"]
    V --> PR[("Proof records, replayable")]
```

From a checkout, `uv sync --frozen --package regulog-integrations --extra pydantic-ai`
installs the PydanticAI adapter; substitute any framework extra below. The packages are not
on PyPI yet. Add `--extra search` for retrieval and its ML dependencies; gates and verification
with supplied rules need neither. Run scripts with `uv run --no-sync python your_script.py`. Each
adapter offers regulog as a tool the model can call, and `ComplianceGate` guards the action itself: wrap the function that places
the order or sends the promotion, and it only runs when regulog releases the call.

| Framework | Extra | Entry points | Package and version tested | Hook used | Verified offline end to end | LLM step exercised | Status |
| --- | --- | --- | --- | --- | --- | --- | --- |
| LangChain | `langchain` | `RegulogComplianceTool`, `ComplianceGate` | `langchain` 1.2.7; newest 1.7.0 | Tool; guarded `StructuredTool` | Yes (`create_agent` + `GenericFakeChatModel`) | No | Verified |
| LangGraph | `langgraph` | `build_compliance_graph()` | `langgraph` 1.0.7; newest 1.3.3 | Graph nodes; guarded tool in `ToolNode` | Yes (compiled graphs) | No (no LLM node) | Verified |
| CrewAI | `crewai` | `ComplianceCrew`, `RegulogComplianceCrewTool` | `crewai` 1.9.0; newest 1.15.52 | Tools; guarded `@tool` | Yes (`Crew.kickoff()` + scripted `BaseLLM`) | No | Verified |
| AutoGen | `autogen` | `compliance_tools()`, `RegulogComplianceAssistant` | `autogen-agentchat` 0.7.5 (newest) | `FunctionTool`s; guarded `FunctionTool` | Yes (`AssistantAgent` + `ReplayChatCompletionClient`) | No | Verified |
| PydanticAI | `pydantic-ai` | `RegulogComplianceTool`, `RegulogRegulationRetriever`, `RegulogOutputGuard` | `pydantic-ai-slim` 2.83.0 | Typed `Tool`s; guarded agent tool; output validator | Yes (`Agent.run()` + `FunctionModel`) | No | Verified |
| Google ADK | `adk` | `RegulogAdkPlugin` | `google-adk` 2.17.1 | Plugin `before_tool_callback` | Yes (`InMemoryRunner` + scripted `BaseLlm`) | No | Verified |
| Claude Agent SDK | `claude` | `RegulogToolGuard`, `RegulogMcpServer`, `RegulogAgentOptions` | `claude-agent-sdk` 0.1.71; newest 0.2.195 | `PreToolUse` hook; in-process MCP server | Partly (real SDK client, scripted CLI transport) | No | Verified at the SDK boundary |

"Verified" means a test builds a real agent in that framework, with the framework's own offline or
scripted model and no API key, and shows a non-compliant action blocked with the cited rule and
proof ID, a compliant one released, and an unknown product or a verifier error failing closed.
The model's own choices are never exercised. CI re-runs each framework with its newest release.
All adapters wrap the same verifier, so the notes under [Status](#status) apply to each of them.
`regulog ui` shows a snippet for each on its Adapters page. Details:
[`packages/regulog-integrations`](packages/regulog-integrations/README.md#compatibility) and the
[integrations docs](https://esploro-group.github.io/regulog/integrations/).

```python
import json
from regulog_integrations.base import ComplianceGate

rules = json.load(open("examples/data/fca_sample_regulations.json"))
gate = ComplianceGate(regulations=rules, client_profile={"knowledge_score": 2, "is_retail": True})

@gate.guard(describe=lambda product, amount: f"Buy £{amount:,} of {product}")
def place_order(product: str, amount: int) -> str:
    return f"order placed: {product} x {amount}"

print(place_order("Bitcoin", 50000))  # not placed: BLOCKED, [COBS_22_2_1R], Proof ID: REGULOG-...
```

---

## Status

regulog is **experimental (v0.3)**. Please read this before relying on it.

- **A verdict is only as good as its rules and facts.** A Datalog derivation is deterministic and
  inspectable *relative to the encoded rules and the facts you supply*. It does not show that the
  rules capture the regulation correctly, or that the facts were extracted correctly. Nothing here
  is legal advice. No rule set in this repository has been reviewed by a regulator or a compliance
  professional. The sample packs and `examples/data/` are short illustrative paraphrases whose IDs
  have not been checked against the FCA Handbook.
- **The built-in `ComplianceVerifier` is a demo.** It derives rules from regulation text with
  keyword triggers (text mentioning "crypto" adds a retail/high-risk rule) and pulls facts from the
  scenario with regexes. The framework adapters use this verifier by default. The sample packs
  behind `regulog demo` and `regulog ui` use hand-written Datalog and a hand-written audit
  checklist instead, but their facts also come from a keyword heuristic.
- **It fails closed.** With no rules, an unrecognised product, or a high-risk product that no
  retrieved rule covers, the verdict is `escalated`, not `released`
  (`on_no_relevant_rule="escalate"`, the default; `"block"` and `"allow"` are opt-in). Retrieval
  can still miss a rule that a covered product needs, so for a small rule pack check every rule.
  `regulations_cited` lists only the rules that fired; `regulations_considered` and
  `regulations_retrieved` list what was checked.
- **A missing client-profile field is not evidence.** A field you leave out takes a default
  (`knowledge_score=3`, `is_retail=true`, ...) and is listed in the verdict's `profile_defaults`.
  When a rule that could fire depends on a defaulted field, such as the suitability rule on
  `knowledge_score` for a high-risk product, the verdict is `escalated`, not `released`
  ([#52](https://github.com/esploro-group/regulog/issues/52)).
- **Dual-engine agreement is reported honestly.** The plain `ComplianceVerifier` runs one engine
  and reports `engines_consistent: null`. The sample packs run both a Datalog encoding and an audit
  checklist and return `refused` when they disagree. In `regulog-runtime`, without the Squirrel VM
  the audit engine reports that it did not evaluate, and the combined proof is not consistent; the
  full `ComplianceEngine` needs an LLM, Soufflé and the Squirrel VM.
- **The server has no authentication by default** (`auth_mode=none`). Run it behind your own
  authenticating proxy. In `mtls` mode it trusts the forwarded client certificate only from
  configured proxy addresses, optionally with a shared secret and pinned fingerprints (see the
  [server README](packages/regulog-server/README.md)). See also [#15](https://github.com/esploro-group/regulog/issues/15) and [#46](https://github.com/esploro-group/regulog/issues/46).
- **The Rust crate (`regulog-core/`) is a prototype.** Similarity search is a placeholder, SRF
  read-back has a known header-size bug ([#9](https://github.com/esploro-group/regulog/issues/9)), and the PyO3 bindings do not compile ([#43](https://github.com/esploro-group/regulog/issues/43)). The
  Python packages do not use it.

---

## Repository layout

| Package | Import | What it contains |
| --- | --- | --- |
| [`regulog-core`](packages/regulog-core/) | `regulog_core` | `PythonDatalogBackend`, `ComplianceVerifier`, proof types, proof records and replay, rule-pack registry. Depends only on `pydantic` and `structlog`. |
| [`regulog-search`](packages/regulog-search/) | `regulog_search` | Regulation retrieval: predicate signatures, two-level search, `ZVectorSearchTool` |
| [`regulog-runtime`](packages/regulog-runtime/) | `regulog_runtime` | Engine interfaces, Soufflé / Squirrel / Python engines, LLM-driven dual-engine `ComplianceEngine` |
| [`regulog-llm`](packages/regulog-llm/) | `regulog_llm` | OpenAI and Ollama adapters, prompt builders |
| [`regulog-pipeline`](packages/regulog-pipeline/) | `regulog_pipeline` | PDF-to-rules agents and verification objects |
| [`regulog-integrations`](packages/regulog-integrations/) | `regulog_integrations` | LangChain, LangGraph, CrewAI, AutoGen, PydanticAI and Claude Agent SDK adapters |
| [`regulog-cli`](packages/regulog-cli/) | `regulog_cli` | The `regulog` command |
| [`regulog-server`](packages/regulog-server/) | `regulog_server` | FastAPI service (`regulog-server`) |
| [`regulog`](packages/regulog/) | `regulog` | Meta-package that depends on all of the above |
| [`regulog-core/`](regulog-core/) (Rust) | crate `regulog_core` | Prototype vector index and SRF rule-file format |

Also: `ui/` (the web UI source, Vue 3 + Tailwind; its build ships in `regulog-server`),
`documentation/` (the docs site), `docs/` (design notes), `examples/` (finance examples, sample
rules, notebooks), `scripts/screenshots/` (regenerates the images above from real runs),
`.claude/skills/` (Claude Code skills used by `RegulogAgentOptions`), and
[AGENTS.md](AGENTS.md) and [llms.txt](llms.txt) for coding agents.

Rule packs for specific regimes are separate distributions registered through the
`regulog.rule_packs` entry-point group. None ship in this repository.

---

## Development

```bash
uv sync --all-packages --all-extras
make test     # pytest for every package, and cargo test for the Rust crate
make lint     # ruff and cargo clippy
make docs     # mkdocs build --strict
```

## Contributing

Contributions are welcome, especially from people who know the rules: a review of an encoded rule
against its source is as valuable as code. Read [CONTRIBUTING.md](CONTRIBUTING.md) and the
[Code of Conduct](CODE_OF_CONDUCT.md). Report security issues privately as described in
[SECURITY.md](SECURITY.md). Changes are listed in [CHANGELOG.md](CHANGELOG.md).

<!-- contributors:start -->
## Contributors

Thank you to everyone who has contributed:

<a href="https://github.com/IagoCarvalho1" title="IagoCarvalho1"><img src="https://github.com/IagoCarvalho1.png?size=96" width="48" height="48" alt="IagoCarvalho1"></a> <a href="https://github.com/exitliqllm" title="exitliqllm"><img src="https://github.com/exitliqllm.png?size=96" width="48" height="48" alt="exitliqllm"></a> <a href="https://github.com/techkayacodes" title="techkayacodes"><img src="https://github.com/techkayacodes.png?size=96" width="48" height="48" alt="techkayacodes"></a> <a href="https://github.com/aswinprem77" title="aswinprem77"><img src="https://github.com/aswinprem77.png?size=96" width="48" height="48" alt="aswinprem77"></a><a href="https://github.com/DEMONCODEX" title="DEMONCODEX"><img src="https://github.com/DEMONCODEX.png?size=96" width="48" height="48" alt="DEMONCODEX"></a><a href="https://github.com/anjalisrgi" title="anjalisrgi"><img src="https://github.com/anjalisrgi.png?size=96" width="48" height="48" alt="anjalisrgi"></a><a href="https://github.com/mahdi-taghi" title="mahdi-taghi"><img src="https://github.com/mahdi-taghi.png?size=96" width="48" height="48" alt="mahdi-taghi"></a><a href="https://github.com/nosmile99" title="nosmile99"><img src="https://github.com/nosmile99.png?size=96" width="48" height="48" alt="nosmile99"></a><a href="https://github.com/dantebo3010" title="dantebo3010"><img src="https://github.com/dantebo3010.png?size=96" width="48" height="48" alt="dantebo3010"></a><a href="https://github.com/zjh2008" title="zjh2008"><img src="https://github.com/zjh2008.png?size=96" width="48" height="48" alt="zjh2008"></a><a href="https://github.com/jishnu1202" title="jishnu1202"><img src="https://github.com/jishnu1202.png?size=96" width="48" height="48" alt="jishnu1202"></a> <a href="https://github.com/kindragos" title="kindragos"><img src="https://github.com/kindragos.png?size=96" width="48" height="48" alt="kindragos"></a><a href="https://github.com/ShreeniG99" title="ShreeniG99"><img src="https://github.com/ShreeniG99.png?size=96" width="48" height="48" alt="ShreeniG99"></a><a href="https://github.com/sunny-chokshi" title="sunny-chokshi"><img src="https://github.com/sunny-chokshi.png?size=96" width="48" height="48" alt="sunny-chokshi"></a><a href="https://github.com/mzbgq29-ui" title="mzbgq29-ui"><img src="https://github.com/mzbgq29-ui.png?size=96" width="48" height="48" alt="mzbgq29-ui"></a><a href="https://github.com/JoseFernandoMunguiaZertuche" title="JoseFernandoMunguiaZertuche"><img src="https://github.com/JoseFernandoMunguiaZertuche.png?size=96" width="48" height="48" alt="JoseFernandoMunguiaZertuche"></a><a href="https://github.com/turfin-logic" title="turfin-logic"><img src="https://github.com/turfin-logic.png?size=96" width="48" height="48" alt="turfin-logic"></a><a href="https://github.com/2k5shubham" title="2k5shubham"><img src="https://github.com/2k5shubham.png?size=96" width="48" height="48" alt="2k5shubham"></a><a href="https://github.com/MohammadaminAlbooyeh" title="MohammadaminAlbooyeh"><img src="https://github.com/MohammadaminAlbooyeh.png?size=96" width="48" height="48" alt="MohammadaminAlbooyeh"></a><a href="https://github.com/humoge7502" title="humoge7502"><img src="https://github.com/humoge7502.png?size=96" width="48" height="48" alt="humoge7502"></a><a href="https://github.com/thisgitbelongtoyash" title="thisgitbelongtoyash"><img src="https://github.com/thisgitbelongtoyash.png?size=96" width="48" height="48" alt="thisgitbelongtoyash"></a><a href="https://github.com/suirindo" title="suirindo"><img src="https://github.com/suirindo.png?size=96" width="48" height="48" alt="suirindo"></a>

Want to join them? Pick a [good first issue](https://github.com/esploro-group/regulog/issues?q=is%3Aissue+is%3Aopen+label%3A%22good+first+issue%22+no%3Aassignee), comment to claim it, and see [CONTRIBUTING.md](CONTRIBUTING.md).
Your merged work also counts toward **[Esploro talent](https://github.com/esploro-group/talent)**, the hub where organisations find and hire people who have shipped esploro-group projects.
<!-- contributors:end -->

## License

Dual-licensed, at your option, under the MIT License ([LICENSE](LICENSE)) or the Apache License,
Version 2.0 ([LICENSE-APACHE](LICENSE-APACHE)). Unless you state otherwise, any contribution you
intentionally submit is dual-licensed as above, without additional terms or conditions.
