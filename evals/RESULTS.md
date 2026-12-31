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
