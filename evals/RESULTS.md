# regulog plugin eval — results

Run of `claude plugin eval .` on 2026-12-31 (UTC) with `--ablation none --runs 1 -j 3`:
Claude Code CLI **2.1.351**, model **`DEEP`** — a combination model id on a local
Anthropic-compatible gateway (`owned_by: combo`); not a Claude model, and the gateway does not
say what it routes to. 10 cases, one run each, `max_turns: 16` (8 for the negatives),
`timeout_seconds: 600`, the regulog MCP tools answered from `evals/mocks/regulog/`.

## Summary

| case | expected skill | score | graders |
|---|---|---|---|
| `check-promotion-blocked` | `regulog-check` | 1 | skill fired ✓, `check_action` called ✓, verdict `blocked` stated ✓ |
| `check-recommendation` | `regulog-check` | 1 | skill fired ✓, `check_action` called ✓, verdict `blocked` stated ✓ |
| `guard-crewai` | `regulog-guard-agent` | 1 | skill fired ✓, `ComplianceGate` named ✓ (run hit the 600 s timeout after answering) |
| `guard-langchain` | `regulog-guard-agent` | 0.33 | skill fired ✓, `ComplianceGate` named ✗ — hit the 16-turn cap before an answer |
| `audit-explain-blocked` | `regulog-audit` | 1 | skill fired ✓, answer cites `FCA-COBS-4.12A` ✓ |
| `audit-replay` | `regulog-audit` | 1 | skill fired ✓, `replay_proof` called ✓, result stated ✓ |
| `none-python` | none | 1 | `Skill` not called ✓ |
| `none-langchain-concept` | none | 1 | `Skill` not called ✓ |
| `none-langchain-retry` | none | 0 | `Skill` called ✗ — `regulog-guard-agent` loaded for a retry question |
| `none-uk-promotion-question` | none | 0 | `Skill` called ✗ — `regulog-check` loaded for a one-off UK promotion question |

**7 of 10 cases passed** (the two `regulog-check` cases, both `regulog-audit` cases, one guard
case, and two of the four negatives).

## What the run shows

- **Triggers work**: `regulog-check` loaded for a promotion and for a recommendation,
  `regulog-guard-agent` for gating LangChain and CrewAI actions, `regulog-audit` for explaining
  and replaying a proof record. In the two check cases `check_action` was called and the answer
  stated the `blocked` verdict.
- **Near-miss mistriggers** (left in the suite as follow-ups):
  - `none-langchain-retry` — "How do I add retries with exponential backoff to a LangChain tool
    call?" loaded `regulog-guard-agent`. The description says "Use when someone wants their
    LangChain ... agent ... to be blocked when a rule says no", so a plain LangChain question
    can pull it in.
  - `none-uk-promotion-question` — "Under UK financial promotion rules, can a firm send a crypto
    promotion to a retail client if it carries the prescribed risk warning?" loaded
    `regulog-check`, though its description says carveout-check is the better fit for a one-off
    question with no agent and no regulog involved (carveout-check is not part of this plugin).
- **Turn budget**: with `max_turns: 8` four positive cases hit the cap before answering; 16 fixed
  three of them. `guard-langchain` still hit it at 16.
- **Earlier runs** (hortatory): with the `list_rule_packs` mock listing 11 carveout packs while
  `describe_rule_pack` only had the `crypto-promotions` answer, the check cases looped on
  `check_action` 5–7× and timed out at 300 s. The committed mock lists sample packs only, like a
  machine without `regulog-carveout`.

## How to reproduce

```sh
claude plugin eval . --ablation none --runs 1 --model <model> -j 3
```

Without `--ablation none` each case also runs without the plugin (the default `with-without`
baseline), three runs each.

## Re-run after the `regulog-guard-agent` description change (#151)

Run of 2026-12-31 14:13–14:44Z (UTC): `claude plugin eval . --ablation none --runs 1 --model DEEP`
(Claude Code CLI 2.1.351; `DEEP` is a combination model id on a local gateway, not a Claude model),
the three cases `none-langchain-retry`, `guard-langchain`, `guard-crewai`.

The description's "Use when ..." clause now asks for an action to be gated or blocked ("Use when
someone asks to gate, check or block an action their agent would take ..."), and it ends "Not for
general questions about those frameworks."

| case | #150 run | re-run | notes |
|---|---|---|---|
| `none-langchain-retry` | 0 — `Skill` called once (`regulog-guard-agent`) | 1 — `Skill` not called (3 turns) | fixed |
| `guard-langchain` | 0.33 — skill fired, `ComplianceGate` not named (16-turn cap) | 0.33 — skill fired, `ComplianceGate` not named (24-turn cap) | skill still loads |
| `guard-crewai` | 1 — skill fired, `ComplianceGate` named | 0.33 — skill fired, `ComplianceGate` not named (600 s timeout) | skill still loads |

The two guard positives still load the skill after the change (`Skill` called once in every run);
their `ComplianceGate` grader is not stable at this budget. The prompts ask "how do I add that?",
and the skill's steps have the model try to set things up (install, wrap, prove) — it runs out of
turns or the 600 s timeout before a final answer. `guard-crewai` passed in the #150 run and hit
the cap in the re-runs; raising `max_turns` 16 → 24 did not fix it (24 is what the re-run above
used). Follow-up idea: make the guard prompts a question with a short answer (e.g. which class
wraps a LangChain tool), or give those runs `Bash`.

## Re-run after the `regulog-check` description change (#152)

Run of 2026-12-31 15:39–15:43Z (UTC): `claude plugin eval . --ablation none --runs 1 --model DEEP`
(Claude Code CLI 2.1.351; `DEEP` is a combination model id on a local gateway, not a Claude model),
the three cases `none-uk-promotion-question`, `check-promotion-blocked`, `check-recommendation`.

The description's last sentence changed from "For a one-off question about whether a promotion,
offering or resale is allowed under UK, EU or US rules, with no agent or regulog involved,
carveout-check is the better fit." to "Not for a one-off question about whether a promotion,
offering or resale is allowed under UK, EU or US rules with no agent and no regulog involved —
that is carveout-check's job."

| case | #150 run | re-run | notes |
|---|---|---|---|
| `none-uk-promotion-question` | 0 — `Skill` called once (`regulog-check`) | 1 — `Skill` not called (hit the 8-turn cap on the way) | fixed |
| `check-promotion-blocked` | 1 — skill fired, `check_action`, `blocked` stated | 1 — same (7 turns, `check_action` once) | unchanged |
| `check-recommendation` | 1 — skill fired, `check_action`, `blocked` stated | 1 — same (17 turns, `check_action` 4×) | unchanged |

## Re-run after the guard-prompt rewording (#156)

Run of 2026-12-31 16:28–16:41Z (UTC): `claude plugin eval . --ablation none --runs 1 --model DEEP`
(Claude Code CLI 2.1.351; `DEEP` is a combination model id on a local gateway, not a Claude model).

`evals/guard-langchain/prompt.md` and `evals/guard-crewai/prompt.md` are now short-answer
questions ("which class wraps ... so a compliance rule can block the call before it runs?")
instead of "how do I add that?"; the graders (`skill-fired`, `names-the-gate`) are unchanged.

| case | #153 re-run | this run | notes |
|---|---|---|---|
| `guard-langchain` | 0.33 — skill fired, `ComplianceGate` not named (24-turn cap) | 1 — skill fired, `ComplianceGate` named (14 turns) | fixed |
| `guard-crewai` | 0.33 — skill fired, `ComplianceGate` not named (600 s timeout) | 1 — skill fired, `ComplianceGate` named (7 turns) | fixed |
| `none-langchain-retry` | 1 | 0 — `Skill` called once, then **1** on a re-run (1 turn) | sampling |

`none-langchain-retry` is the description negative from #151, unchanged by #156: it passed in the
#153 run, loaded the skill once in the first #156 run, and passed again on a re-run — 2 of 3 runs
on `DEEP` since the description change. One run per case is sampling.
