# regulog

![regulog](assets/logo.svg){ width="260" }

**Compliance checks inside your finance AI agents.** Put a rule check between an AI adviser,
trading agent or onboarding bot and the customer. A non-compliant action is blocked before it
happens, with the rule it broke and a trail your compliance team can replay.

Part of [Esploro](https://www.esploro.group).

!!! warning "Status: experimental (v0.3)"
    regulog is research-grade software. The rule sets shipped as examples are illustrative
    paraphrases and have not been reviewed by a regulator or a compliance professional. A
    verdict is only as correct as the rules and facts you give it; it is not legal advice.
    See the [README's Status section](https://github.com/esploro-group/regulog#status) for the
    known gaps. When no rule covers a request, the verifier escalates rather than releasing it.

    Some pages in this site still describe the pre-0.3 single-package API (`RegulogEngine`,
    `RegulogConfig`), which no longer exists. In v0.3 the code is split into packages such as
    `regulog_core`, `regulog_search`, `regulog_pipeline` and `regulog_integrations`; see
    [Workspace structure](architecture/workspace.md).

!!! tip "Need certified rule packs?"
    regulog is the agent integration layer. For regulation accuracy (verbatim corpora, fail-closed
    verdicts, pinned provision citations) see [carveout](https://github.com/esploro-group/carveout).

---

## What a fintech team gets

| Job | How regulog fits |
| --- | --- |
| An AI adviser or chat agent must not send a non-compliant **financial promotion** (FCA, MiCA, SEC) | Check each draft before it is sent; block it with the cited rule or release it. |
| A **suitability or appropriateness** check before an agent recommends a product | Wrap the recommendation step of a LangGraph or CrewAI workflow with the verifier. |
| **Pre-checks on a trading or treasury agent's** orders and tool calls | Make the verifier a tool the agent must call first, or call `regulog-server` from the order path. |
| **KYC/AML rules** in an onboarding flow | Encode them as Datalog over onboarding facts and run them per applicant. |
| An **auditable trail** for compliance teams and supervisors | Persist each verdict as a proof record (inputs, verdict, derivation, rule-pack hash) and replay it later. |

![An AI adviser's draft retail Bitcoin promotion with a £50 bonus and no risk warning is blocked before sending, citing two illustrative FCA COBS 4.12A rules, with the Datalog derivation, the audit trail and a proof record. A second draft with the risk warning is released.](assets/screenshots/promotion-gate.png)

*A real run of `examples/finance/promotion_gate.py`. The FCA rules are illustrative paraphrases.*

---

## How it works

```mermaid
flowchart LR
    A["Finance agent"] -->|"proposed action"| B["regulog adapter"]
    B --> R["Retrieve rules"]
    R --> D["Datalog engine<br/>derivation"]
    R --> S["Audit-trail engine<br/>readable trace"]
    D --> C{"Agree?"}
    S --> C
    C -->|"no violation"| OK["Release"]
    C -->|"violation"| NO["Block + cited rule"]
    C -->|"disagree"| REF["Refuse"]
    OK --> P[("Proof record")]
    NO --> P
    REF --> P
```

- **Adapters** for LangChain, LangGraph, CrewAI, AutoGen, PydanticAI and the Claude Agent SDK.
- **Datalog** (pure-Python backend, optional Soufflé) records which rule fired on which facts.
- **Audit-trail engine** (Squirrel VM, optional) produces a human-readable trace alongside it.
- **Ingestion pipeline** turns regulatory PDFs into candidate rules for human review.
- **Proof records** with content-hashed rule packs, replayable with `regulog replay`.

---

## Try it

No API keys and no network after install:

```bash
git clone https://github.com/esploro-group/regulog && cd regulog
uv sync --all-packages --all-extras
uv run regulog demo      # the tour in your terminal
uv run regulog ui        # the same in your browser, on 127.0.0.1
uv run regulog guide     # commands, verdict JSON and exit codes, for coding agents
```

See [Try it in a minute](getting-started/try-it.md) for what each step shows, and
[Using regulog from a coding agent](reference/coding-agents.md) for the JSON contract.

In Python, with a bundled sample pack:

```python
from regulog_core.samples import evaluate

result = evaluate("crypto-promotions", "Get a £50 bonus when you buy your first Bitcoin!")
print(result.verdict)              # blocked
print(result.regulations_cited)    # the rules that fired
```

---

## Where next

<div class="grid cards" markdown>

-   :material-rocket-launch: **Getting started**

    [:octicons-arrow-right-24: Installation](getting-started/installation.md)

-   :material-puzzle: **Agent framework integrations**

    LangChain, LangGraph, CrewAI, AutoGen, PydanticAI, Claude Agent SDK

    [:octicons-arrow-right-24: Integrations](integrations/index.md)

-   :material-bank: **Finance examples**

    [:octicons-arrow-right-24: FCA adviser bot](examples/fca-compliance-bot.md)

-   :material-sitemap: **Architecture**

    [:octicons-arrow-right-24: Workspace structure](architecture/workspace.md)

</div>

---

## License

regulog is dual-licensed under the [MIT License](https://github.com/esploro-group/regulog/blob/main/LICENSE)
or the [Apache License 2.0](https://github.com/esploro-group/regulog/blob/main/LICENSE-APACHE), at your option.
