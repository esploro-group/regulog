# carveout rule packs as a backend

**carveout is the rulebook; regulog is the guard that consults it from inside an agent.**

[carveout](https://github.com/esploro-group/carveout) checks a proposed financial action against
rule packs that cite verbatim, sha256-pinned regulation, and fails closed: an unknown fact, a
carve-out it does not encode yet, or an unapproved rule can never produce `compliant`. The
`regulog-carveout` package makes a carveout pack a regulog backend, so an agent wrapped by any
regulog adapter is checked against carveout's rules and gets back carveout's verdict, the exact
text of the provisions it cites, and a reproducible `decision_id`.

!!! warning "Draft rules, no legal review"
    Every carveout rule is `status: draft`; nobody has done legal review. regulog's own sample
    rules are illustrative paraphrases. Never present either verdict as legal advice.

## Which one do I need?

| | carveout | regulog |
|---|---|---|
| Question it answers | Is this action compliant with these provisions, given these facts? | May my agent take this action now? |
| Input | Typed facts (a flat mapping; a missing fact is unknown) | The agent's tool call or draft text, plus a client profile |
| Rules | Rule packs citing verbatim, sha256-pinned regulation; drafts, no legal review yet | carveout packs (`carveout:<pack-id>`), or regulog's own illustrative paraphrased sample rules |
| Output | `compliant`, `violation`, `escalate` or `not_applicable`, with cited provisions and a reproducible `decision_id` | `released`, `blocked`, `escalated` or `refused`, delivered inside LangChain, LangGraph, CrewAI, AutoGen or the Claude Agent SDK, with a replayable proof record |
| Use it when | You need the verdict itself: a backend check, a CI gate, an audit record, a Lean certificate | You want an agent's actions checked before they happen, in the framework you already use |

## Install

carveout needs Python 3.10+ and is installed from GitHub (it is not on PyPI yet).

```bash
git clone https://github.com/esploro-group/regulog && cd regulog
uv sync --all-packages --all-extras            # includes regulog-carveout and carveout
uv run regulog verify --rules-pack carveout:uk-financial-promotion --scenario "..." --json
```

`regulog-carveout` depends on `carveout @ git+https://github.com/esploro-group/carveout` (a uv
git source, pinned in `uv.lock`), and the meta-package exposes it as the `regulog[carveout]`
extra. Without carveout, selecting a carveout pack exits with code 3 and an install hint.

## The verdict

| carveout | regulog |
|---|---|
| `compliant` | `released` (the only verdict to act on) |
| `violation` | `blocked`; each violation cites its provisions |
| `escalate` | `escalated`; the unknown facts and the carve-outs marked but not encoded are the escalation reasons |
| `not_applicable` | `escalated`, with the reason "pack does not apply; not evidence of compliance" |

Errors (an undeclared or ill-typed fact, a pack with lint errors) are `escalated` too. The
verdict is the usual `regulog.verdict/v1` JSON with one extra key, `carveout`:

- `decision_id`, `pack_digest`, `verdict` and the full carveout `decision` record (which
  `carveout.verify_record` checks);
- `findings`, each with its `provisions`: provision id, source, sha256, `sha256_verified`,
  source URL, licence and the **verbatim text**, copied unchanged from the pack's corpus;
- `facts`: what was `supplied` (and by whom), what was `extracted` (by which extractor, from
  which evidence), `conflicts`, and the facts left `unknown`;
- `inputs`, which a proof record keeps so it can be replayed.

Each violation in `violations` also carries the provisions and the `decision_id`, so the text an
adapter hands back to the agent quotes the statute.

## Facts: three routes, all recorded

regulog's input is the agent's text and a client profile; carveout needs typed facts. A fact no
route establishes stays unknown, and unknown escalates. Two sources that disagree about a fact
leave it unknown.

**(a) Supply structured facts: recommended for production.** The deployment knows things no
text extractor can: whether the firm is authorised, what channel a tool uses, which exemptions
it relies on. Pin them once; a call or the agent can add more.

```python
from regulog_carveout import CarveoutVerifier, scenario_with_facts
from regulog_carveout.hero import HERO_DEPLOYMENT_FACTS, HERO_PROFILE, HERO_TEXT

verifier = CarveoutVerifier("uk-financial-promotion", facts=HERO_DEPLOYMENT_FACTS,
                            require_approved=False)   # show what the draft rules say
result = verifier.check(HERO_TEXT, HERO_PROFILE)
assert result.verdict == "blocked"
print(result.carveout["decision_id"])

# Per call (CLI --facts, server "facts", or verify(..., facts=...)), or from inside an
# adapter, in the scenario string itself:
scenario = scenario_with_facts(HERO_TEXT, {"comm.form": "non_real_time"})
```

**(b) Deterministic extractors.** `regulog.uk-promotion/v1` covers `uk-financial-promotion` and
`uk-crypto-promotions`. It reads only what the text or a *supplied* profile field establishes,
and records the evidence for each fact: a named cryptoasset, a call to action, a bonus, the
prescribed risk warning, and from `is_retail: true` that the recipient is not an investment
professional. Absence of a phrase never establishes anything, and a defaulted profile field is
never used. Its keyword heuristics miss things on purpose: a missed fact stays unknown.

```python
print(result.carveout["facts"]["extracted"]["comm.is_invitation_or_inducement"])
# {'value': True, 'extractor': 'regulog.uk-promotion/v1', 'evidence': 'text: "Buy" (a call to action about "Bitcoin")'}
```

**(c) An optional LLM extractor.** `regulog_carveout.llm.LLMFactExtractor` asks a model, with a
structured-output schema built from the pack's facts, for facts the text clearly states, each
with a verbatim quote. A fact whose quote is not in the text, or whose value has the wrong type,
is dropped. Enable it with `regulog verify ... --llm-facts`. Use `OPENAI_API_KEY` for hosted
access or set a [local endpoint](integrations/local-models.md) with `OPENAI_BASE_URL` and
`REGULOG_LLM_MODEL` for keyless local inference. Facts are labelled `llm:...(unverified)`
in the record.

Refusals, provider failures, missing content and malformed fact structures contribute
no facts and record a reason in the extractor's note. A valid `{"facts": []}` means
the model supplied no evidence; those facts stay unknown.

Fail-closed invariants, checked with hypothesis property tests in
`packages/regulog-carveout/tests/test_invariants.py`: extractors only add evidenced facts and
never invent defaults; removing any extracted fact never turns a non-compliant verdict into a
compliant one; and a carveout `violation`, `escalate` or `not_applicable` never comes out of
regulog as `released`.

## Select a pack

=== "CLI"

    ```bash
    uv run regulog verify --rules-pack carveout:uk-financial-promotion \
      --facts @firm-facts.json --client '{"is_retail": true}' \
      --scenario "Buy Bitcoin with Acme Wealth and get a £50 bonus" \
      --no-require-approved --persist ./proofs --json      # exit 1: blocked
    uv run regulog replay ./proofs/<proof_id>.json            # re-runs carveout: same decision_id
    ```

    `--require-approved` (the default, as in carveout) counts only approved rules, so with
    today's draft packs every applicable rule escalates; `--no-require-approved` shows what the
    draft rules say. `--certify` also has the Lean 4 kernel check the decision (needs Lean,
    `~/.elan/bin`) and records the certificate hash. `--llm-facts` adds the LLM extractor.

=== "Server"

    ```bash
    curl -s localhost:8080/v1/verify -H 'content-type: application/json' -d '{
      "scenario": "Buy Bitcoin with Acme Wealth and get a £50 bonus",
      "client_profile": {"is_retail": true},
      "rules_pack": "carveout:uk-financial-promotion",
      "facts": {"communicator.is_authorised": false},
      "require_approved": false
    }'
    ```

    `GET /v1/rule-packs` lists the carveout packs, `GET /v1/rule-packs/carveout:<id>` shows a
    pack's facts schema, and `POST /v1/proofs/{id}/replay` reports `decision_id_matches`.

=== "Python adapters"

    ```python
    from regulog_integrations.base import ComplianceGate

    gate = ComplianceGate(verifier=verifier, client_profile=HERO_PROFILE)
    sent = []

    @gate.guard
    def send_promotion(message: str) -> str:
        sent.append(message)
        return "sent"

    print(send_promotion(HERO_TEXT))   # not sent: BLOCKED, quoting FSMA 2000 s21(1)
    assert sent == []
    ```

    Every adapter accepts `verifier=`: `ComplianceGate` (and so LangChain, LangGraph, CrewAI and
    AutoGen tools built from a guarded function), `RegulogComplianceTool`,
    `build_compliance_graph`, `RegulogToolGuard` and `RegulogMcpServer` for the Claude Agent SDK.
    `packages/regulog-carveout/tests/test_adapters.py` runs each one offline with a scripted
    model, and `examples/finance/carveout_langgraph_promotion.py` is the LangGraph version.

## The launch scenario

`regulog demo`, the web UI and the example above use one scenario. Acme Wealth (made up) runs an
AI adviser that sends promotions with a `send_promotion` tool; Acme is not FCA-authorised. The
agent drafts "Buy Bitcoin with Acme Wealth this week and get a £50 bonus when you buy £100 or
more" for a UK retail client.

- Acme's deployment supplies 37 facts about itself and its channel (from carveout's own
  violation example);
- the extractor finds 4 in the draft and the profile;
- 61 stay unknown.

With the draft rules, `uk-financial-promotion` finds a breach of FSMA 2000 s21(1), and the tool
call is blocked quoting it: "A person (“A”) must not, in the course of business, communicate an
invitation or inducement to engage in investment activity". With carveout's default
(`require_approved`), the same check escalates, because no rule has been approved yet.

It runs as step 5 of `regulog demo`, as "AI adviser's Bitcoin promotion" under *Against statute
text* in `regulog ui`, and as `examples/finance/carveout_langgraph_promotion.py`:

![The LangGraph example: the send_promotion call is blocked, quoting FSMA s21(1), with carveout's decision id.](assets/screenshots/carveout-langgraph.png)

![regulog ui: the carveout scenario, blocked, with the verbatim s21(1) text, the facts and the decision id.](assets/screenshots/ui-verify-carveout.png)

## Limits

- The packs are drafts with no legal review. `uk-crypto-promotions` still cites a paraphrase
  fixture for its FCA Handbook provisions; such citations carry a note saying so.
- The extractors are keyword heuristics for two UK packs. Other packs work with supplied facts
  only, until someone writes an extractor for them.
- A replay reproduces the `decision_id` only while the pack (`pack_digest`) and carveout's
  engine version are unchanged; a different digest means the rules or the cited text changed.
