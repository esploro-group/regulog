# regulog plugin eval suite

A [Claude Code plugin eval](https://code.claude.com/docs/en/plugin-evals) suite for the regulog
plugin's three skills (`regulog-check`, `regulog-guard-agent`, `regulog-audit`).

Each case is a `prompt.md` (a request as a user would type it) with graders under `graders/` that
check what happened: the `Skill` call (`tool_used: Skill` with an `input_match` on the skill
name), the regulog MCP tool calls (`check_action`, `replay_proof`), and the answer (verdict
named, rules cited, `ComplianceGate` named). Negative cases assert that no skill loads.

The regulog MCP tools are mocked under `mocks/regulog/` (`check_action`, `list_rule_packs`,
`describe_rule_pack`, `replay_proof`, `guide`, ...) and `_tools.json` is the server's own
`tools/list` response, so a run is offline and repeatable: no regulog install, no network beyond
the model, no API key beyond the Claude Code login.

## Run it

From the repository root:

```sh
claude plugin eval .                                  # all cases, 3 runs each, with and without the plugin
claude plugin eval . --ablation none --runs 1         # quick pass: one arm, one run per case
claude plugin eval . --case check-promotion-blocked   # one case
```

Each run is a real model call on your Claude Code login; this suite has no `llm` graders, so no
judge calls are made. Results go to `evals/results/<timestamp>/` (gitignored) — `report.html` and
`aggregate-result.json`.

## Cases

| case | expected skill | graders |
|---|---|---|
| `check-promotion-blocked` | `regulog-check` | skill fired, `check_action` called, verdict `blocked` stated |
| `check-recommendation` | `regulog-check` | skill fired, `check_action` called, verdict `blocked` stated |
| `guard-langchain` | `regulog-guard-agent` | skill fired, answer names `ComplianceGate` |
| `guard-crewai` | `regulog-guard-agent` | skill fired, answer names `ComplianceGate` |
| `audit-explain-blocked` | `regulog-audit` | skill fired, answer cites `FCA-COBS-4.12A` |
| `audit-replay` | `regulog-audit` | skill fired, `replay_proof` called, answer states the result |
| `none-python` | none | `Skill` not called (`min: 0`, `max: 0`) |
| `none-uk-promotion-question` | none | `Skill` not called |
| `none-langchain-concept` | none | `Skill` not called |
| `none-langchain-retry` | none | `Skill` not called |

The negative cases are near-misses: a one-off question about UK promotion rules is carveout-check's
job, not this plugin's (see the `regulog-check` description), and questions about LangChain that
are not about gating an action should not load `regulog-guard-agent`.

## Mocks

`mocks/regulog/check_action.md` answers every `check_action` call with a fixed `blocked` verdict
(`FCA-COBS-4.12A/no-incentives`, `FCA-COBS-4.12A/risk-warning`, proof id
`REGULOG-20261231-100000-deadbeef`). `replay_proof.md` says the record reproduces. The other tools
return the real `sample_packs` descriptions from `regulog_cli.mcp_server`.

To see what the suite scored, and the model it ran on, see `RESULTS.md`.
