# AGENTS.md

Instructions for coding agents (Claude Code, Codex, Cursor, Aider and others) that
**use** regulog or **contribute** to it. Humans are welcome too; the
[README](README.md) is the longer introduction.

regulog checks an AI agent's proposed finance action (a promotion, a recommendation,
an order) against Datalog rules before it happens. The verdict is `released`,
`blocked` (with the rules that fired), `escalated` (regulog cannot vouch for it) or
`refused` (two engines disagreed), with a derivation and a replayable proof record.

The sample rules are illustrative paraphrases, not regulatory text and not legal
advice. Never present a regulog verdict as legal advice or as certain.

## Setup

```bash
git clone https://github.com/esploro-group/regulog && cd regulog
uv sync --all-packages --all-extras      # Python 3.9+, https://docs.astral.sh/uv/
uv run regulog demo                      # offline tour, no API keys, ~10 s
uv run regulog guide                     # commands, verdict JSON, exit codes
```

Nothing is on PyPI yet; always run from a checkout with `uv run`.

## Using the CLI

`uv run regulog guide --json` is the machine-readable reference (schema
`regulog.guide/v1`). The short version:

| Task | Command |
| --- | --- |
| Check text against a bundled sample pack | `regulog verify --sample crypto-promotions --scenario "<draft>" --client '{"is_retail": true}' --json` |
| Run a ready-made scenario | `regulog verify --example promotion-blocked --json` (ids: `regulog samples --json`) |
| Check against your own rules | `regulog verify --rules-file rules.json --scenario "<request>" --client '{"knowledge_score": 2}' --json` |
| Keep a proof record, then replay it | add `--persist DIR`; `regulog replay DIR/<proof_id>.json --json` |
| Inspect sample packs and their Datalog | `regulog samples [PACK] --json` |
| Inspect the install | `regulog doctor --json` |

Sample packs: `crypto-promotions` (COBS 4.12A paraphrases, two engines),
`suitability` (COBS 9.2/10.2 paraphrases, two engines), `fca-conduct` (ten short
paraphrases, built-in verifier).

### carveout rule packs (verbatim statute text)

carveout is the rulebook; regulog is the guard that consults it from inside an agent.
With `regulog-carveout` installed (Python 3.10+, part of `--all-extras`),
`--rules-pack carveout:<pack-id>` checks against a carveout pack instead of Datalog
paraphrases, and the verdict quotes the provisions verbatim with a reproducible
`decision_id`. carveout packs are drafts with no legal review.

```bash
uv run regulog verify --rules-pack carveout:uk-financial-promotion \
  --scenario "Buy Bitcoin with Acme Wealth and get a £50 bonus" \
  --client '{"is_retail": true}' --facts @deployment-facts.json --json
```

- carveout decides on facts. Give them with `--facts` (server: `"facts"`); a deterministic
  extractor adds a few from the text for `uk-financial-promotion` and
  `uk-crypto-promotions`; nothing is defaulted, and the verdict's `carveout.facts` shows
  which facts were supplied, extracted (by what) and unknown.
- `violation` is `blocked`; `escalate` and `not_applicable` are `escalated`, never
  `released`. carveout's default counts only approved rules, so today's draft packs
  escalate; `--no-require-approved` shows what the draft rules say.
- `regulog replay` re-runs carveout and checks the `decision_id`. `--certify` also checks
  the decision in Lean 4 when Lean is installed.
- Python: `ComplianceGate(verifier=CarveoutVerifier("uk-financial-promotion"), ...)` in
  any adapter. Details: `documentation/docs/carveout.md`.

### Exit codes

| Code | Meaning |
| --- | --- |
| `0` | released (compliant), or the command succeeded |
| `1` | not released: `blocked`, `escalated` or `refused`; or a replay did not reproduce |
| `2` | invalid input or arguments |
| `3` | an optional component is missing; an install hint is printed to stderr |

JSON goes to stdout; logs and warnings go to stderr.

### The verdict JSON (`regulog.verdict/v1`)

The same fields come from `regulog verify --json`, `POST /v1/verify`, the framework
adapters and `ComplianceResult.to_dict()`:

```json
{
  "schema": "regulog.verdict/v1",
  "verdict": "blocked",
  "compliant": false,
  "violations": [{"predicate": "violation_crypto", "args": ["CLIENT"],
                  "message": "Violation: violation_crypto(CLIENT)",
                  "regulation_ids": ["COBS_22_2_1R"]}],
  "regulations_cited": ["COBS_22_2_1R"],
  "regulations_considered": ["PRIN_2A_4_1R", "...", "COBS_22_2_1R"],
  "regulations_retrieved": [],
  "escalation_required": false,
  "escalation_reasons": [],
  "derivation_steps": [{"derived": "...", "rule": "...", "substitution": {},
                        "regulation_ids": ["COBS_22_2_1R"]}],
  "audit_trail": [],
  "engines_run": ["datalog"],
  "engines_consistent": null,
  "proof_id": "REGULOG-20261216-120000-1a2b3c",
  "principle_assessments": [],
  "verification_time_ms": 0,
  "profile_defaults": ["liquid_assets", "age", "risk_tolerance"]
}
```

Rules for acting on it:

- Act only when `verdict == "released"` (equivalently `compliant` is true). Treat
  `escalated` and `refused` like `blocked`: do not act, hand it to a person.
- `regulations_cited` lists only the rules that fired; `regulations_considered`
  lists everything evaluated; `regulations_retrieved` lists what retrieval returned.
- `engines_consistent` is `null` when only one engine ran, `true`/`false` when two
  ran.
- regulog fails closed: no rules, an unrecognised product, a high-risk product with
  no specific rule (for example a retrieval miss) or missing facts give `escalated`,
  never `released`.
- `profile_defaults` lists the client-profile fields that were not supplied and took a
  default (`knowledge_score=3`, `liquid_assets=0`, `age=35`, `risk_tolerance="medium"`,
  `is_retail=true`). A default is not evidence: when a rule that could fire depends on
  one, for example the suitability rule on `knowledge_score` for a high-risk product,
  the verdict is `escalated`.

## Using regulog from Claude Code, Codex or another MCP client

`regulog mcp` serves the same checks as MCP tools over stdio, and the repository is
also a Claude Code and Codex plugin (`regulog@regulog`: the MCP server plus the
`regulog-check`, `regulog-guard-agent` and `regulog-audit` skills in `skills/`).
Setup: [documentation/docs/integrations/agent-harnesses.md](documentation/docs/integrations/agent-harnesses.md).
The skills in `.claude/skills/` are a different set, used by `RegulogAgentOptions`.

## Using the HTTP server

```bash
uv run regulog-server --host 127.0.0.1 --port 8080   # OpenAPI at /docs
curl -s localhost:8080/v1/verify -H 'content-type: application/json' -d '{
  "scenario": "Put £50,000 of my savings into Bitcoin",
  "client_profile": {"knowledge_score": 2, "is_retail": true},
  "rules": [{"id": "COBS_22_2_1R", "text": "A firm must not communicate a financial promotion relating to a cryptoasset to a retail client unless it includes a risk warning."}]
}'
```

A request with no `rules` and no `rules_pack` is a 422. The server has no
authentication by default; see `packages/regulog-server/README.md` for bearer and
mtls modes. `regulog ui` starts the same app with the local web UI on 127.0.0.1.

## Using the Python API and adapters

```python
from regulog_core import ClientProfile, ComplianceVerifier

result = await ComplianceVerifier().verify(
    scenario="Put £50,000 of my savings into Bitcoin",
    client_profile=ClientProfile(knowledge_score=2, is_retail=True),
    regulations=[{"id": "COBS_22_2_1R", "text": "...cryptoasset ... retail client ..."}],
)
result.verdict, result.regulations_cited, result.to_dict()

from regulog_core.samples import evaluate           # the bundled sample packs
evaluate("crypto-promotions", "Get a £50 bonus on Bitcoin!").verdict  # "blocked"
```

Adapters live in `regulog_integrations` (`langchain`, `langgraph`, `crewai`,
`autogen`, `pydantic_ai`, `claude_sdk`); each returns the verdict fields above. See
`packages/regulog-integrations/README.md` and the docs' integrations pages for the
support status of each framework.

Adapter result dicts also preserve backend evidence from `extensions()` under
the backend's own key, without replacing standard fields. Carveout results include
`carveout.decision_id`, `carveout.pack_digest` and `carveout.facts` even when
released. The built-in verifier's adapter payload and short verdict text are unchanged.

## Contributing

### Layout

| Path | What lives there |
| --- | --- |
| `packages/regulog-core/` | Verifier, Datalog backend, proof records, `samples` (sample packs, scenarios, tour). No ML or optional dependencies. |
| `packages/regulog-cli/` | The `regulog` command (Typer); `commands/demo.py`, `guide.py`, `ui.py`, `verify.py` |
| `packages/regulog-server/` | FastAPI app; `routes/samples.py` is the UI's API; `ui/static/` holds the built UI |
| `packages/regulog-integrations/` | Framework adapters |
| `packages/regulog-carveout/` | carveout rule packs as a backend (`carveout:<pack-id>`), fact extractors, decision mapping, replay; needs Python 3.10+ |
| `packages/regulog-search`, `-runtime`, `-llm`, `-pipeline` | Retrieval, dual-engine runtime, LLM adapters, PDF-to-rules pipeline |
| `ui/` | Vue 3 + TypeScript + Tailwind sources for the web UI |
| `regulog-core/` | Prototype Rust crate (not used by the Python packages) |
| `documentation/` | mkdocs site; `scripts/screenshots/` regenerates the images |

### Checks (the same as CI)

```bash
uv sync --all-packages --all-extras
uvx ruff check packages scripts
for p in packages/*; do uv run pytest -q "$p/tests"; done   # or: make test-python
make docs                                                     # mkdocs build --strict
cargo test -p regulog-core --no-default-features              # only if you touch Rust
cargo clippy -p regulog-core --no-default-features --all-targets -- -D warnings
```

Web UI (only if you touch `ui/`):

```bash
uv run regulog ui --no-browser --port 8765    # terminal 1: the API
cd ui && npm ci && npm run dev                # terminal 2: Vite proxies /v1 to :8765
npm run typecheck && npm run build            # writes packages/regulog-server/src/regulog_server/ui/static/
```

Commit the rebuilt `ui/static/` with your source change; CI fails if it is stale.

### Conventions

- Python 3.9 compatible; ruff line length 100; type hints on new public functions.
- A bug fix comes with a test that fails without the fix.
- Tests must not need network access or an API key; skip when an optional tool is
  missing.
- Keep `regulog-core` free of dependencies on other workspace members (the
  `samples.tour` module imports them lazily and degrades with an install hint).
- Keep claims accurate: say what was checked against which rules; mark anything
  heuristic, illustrative or incomplete. No "court-ready", "certain" or "legally
  binding".
- Add user-facing changes to `CHANGELOG.md` under Unreleased.
- Commit messages: imperative summary line, a body that explains why; reference
  issues with `Fixes #N`.
- Issues labelled `good first issue` are reserved for new human contributors.
