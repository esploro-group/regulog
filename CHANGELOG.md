# Changelog

All notable changes to this repository are recorded here. Each package under
`packages/` also keeps its own `CHANGELOG.md` with package-level detail.

The format follows [Keep a Changelog](https://keepachangelog.com/en/1.1.0/), and
packages use [Semantic Versioning](https://semver.org/spec/v2.0.0.html). Nothing
has been published to PyPI or crates.io yet.

## [Unreleased]

### Added
- Haystack confirmation strategy (`RegulogConfirmationStrategy`) for Agent `before_tool` hooks, fail closed (#155).
- `regulog-check` skill description: ends "Not for a one-off question about whether a promotion, offering or resale is allowed under UK, EU or US rules with no agent and no regulog involved — that is carveout-check's job.", so that prompt no longer loads the skill; eval re-run in `evals/RESULTS.md` (#152).
- `regulog-guard-agent` skill description: the "Use when" clause now asks for an action to be gated or blocked and ends "Not for general questions about those frameworks", so a general LangChain question no longer loads it; eval re-run in `evals/RESULTS.md` (#151).
- Claude Code plugin eval suite (`evals/`): 10 cases for the three skills with mocked regulog MCP tools — skill choice (positive and near-miss negatives), `check_action` before the verdict, `replay_proof`, `ComplianceGate` and the rules cited — run with `claude plugin eval .` (#64).
- DSPy integration: `RegulogDSPyCallback` records every `dspy.Tool` call and LM call as a regulog proof record (tool name, canonical args digest, call id, outcome; model name and token usage for LM calls, prompt and response text excluded, LM text behind an opt-in flag). Sink failures are logged and counted, never raised; `proof_dir` writes a hash chain checkable with `regulog verify-record --chain`. Blocking lives in `guard_tool`, which wraps a tool's function with `ComplianceGate.guard` because DSPy swallows callback exceptions (#140).
- **verify-record --chain**: checks that a folder of proof records links by prev_record_sha256, so a deleted or reordered record is caught (first producer: voicegate) (esploro-group/voicegate#27)
- Microsoft Agent Framework adapter: approval records carry the function call_id (joinable to the framework's tool span), the run/session and trace ids, and name the canonical form behind arguments_sha256 (#118)

### Fixed
- Framework adapter result dicts preserve backend evidence extensions, including carveout decision IDs and fact provenance for released verdicts, without changing built-in verifier payloads (#59).

### Changed
- Refreshed `uv.lock` and `Cargo.lock` so locked dependencies sit at or above their first patched release (aiohttp, Pillow, filelock, transformers, virtualenv, urllib3, PyJWT, the langchain family, cryptography, python-multipart, torch, starlette and others). The Python 3.9 resolution and, where the fix needs Python 3.11, the 3.10 resolution keep older versions until the supported Python range is decided (#136). crewai stays at 1.6.1 with the json-repair override.
- Rust crate: the `pyo3` requirement moves from 0.20 to 0.29 (the optional bindings did not build before and still need porting) and `pdf-extract` from 0.6 to 0.12, which brings `lopdf` 0.42.

### Added
- `regulog verify-record DIR [--json]` checks `*.json` files in name order, reports each result and the totals, and exits 1 if any record was tampered with (#128).
- Proof records carry `record_sha256`, a SHA-256 over their canonical JSON, and `regulog verify-record FILE` (or `regulog_core.verify_record`) reports whether a stored record is `valid`, `tampered` (exit 1) or has no hash because it predates the field (#92).
- Google ADK adapter: `RegulogAdkPlugin` checks each tool call with regulog before it runs (#79).
- CrewAI: `RegulogToolCallHook`, a before-tool-call hook that blocks any tool call regulog does not release, failing closed on errors (#83).
- PydanticAI adapter (#33): `regulog_integrations.pydantic_ai` exposes the verifier and regulation retriever as typed `Tool`s, adds `RegulogOutputGuard` as an output validator that fails closed when the agent's final output is not released, and works with `ComplianceGate`-guarded typed action tools. New `pydantic-ai` extra, offline finance example (`examples/finance/pydantic_ai_adviser.py`) and integrations docs page.
- LangChain: `RegulogToolMiddleware`, an `AgentMiddleware` for `create_agent(middleware=[...])` that blocks any tool call regulog does not release (#84).
- regulog-server `auth_mode=api_keys`: several clients, each with its own API key stored only as a SHA-256 digest, a client id and scopes (`verify`, `proofs:read`, `proofs:replay`, `rule-packs:read`, `metrics:read`, `admin`), enforced per route (401/403). Stored proofs are scoped to the client that made them. New `protect_metrics` setting puts `/v1/metrics` behind auth. Existing modes are unchanged (#46).
- Microsoft Agent Framework adapter: `RegulogFunctionMiddleware` checks each function call with regulog before it runs, and `RegulogApprovalAudit` records each tool-approval decision as a regulog proof record (#82).
- **A Claude Code and Codex plugin** (`.claude-plugin/`, `.mcp.json`, `skills/`,
  `commands/`): install with `claude plugin marketplace add esploro-group/regulog` and
  `claude plugin install regulog@regulog` (Codex: `codex plugin marketplace add` and
  `codex plugin add regulog@regulog`). Three skills (`regulog-check`,
  `regulog-guard-agent`, `regulog-audit`), `/regulog:check` and `/regulog:doctor`.
- **`regulog mcp`**: regulog's tools over MCP on stdio (`list_rule_packs`,
  `describe_rule_pack`, `check_action`, `replay_proof`, `run_demo`, `guide`), in the new
  `mcp` extra of `regulog-cli` (Python 3.10+). `regulog-cli` also gains a `carveout`
  extra. Setup for Claude Code, Codex, Cursor and Gemini CLI:
  `documentation/docs/integrations/agent-harnesses.md`.
- **`check_action` returns a compact summary by default**: a new `detail` argument
  (`"summary"`, the default, or `"full"`). The summary keeps the verdict, the rules cited,
  violations, escalation reasons with unknown facts grouped by prefix and counted,
  `profile_defaults` and `proof_id`, and for carveout packs `decision_id`, `pack_digest` and
  the cited provisions' text: about 5 KB instead of 55 KB for
  `carveout:uk-financial-promotion`. `detail="full"` returns the full verdict JSON as
  before (#62).

### Fixed (correctness and fail-open bugs)
- Framework adapter install hints and docs now use source-checkout commands; retrieval is an opt-in `search` extra, with clean-install CI checks that the PydanticAI extra excludes torch, transformers and spaCy (#116).
- Model failures now escalate each affected judge principle with a reason; proof generation preserves refusal text and provider error types, and fact extraction rejects unusable replies. Added offline failure matrices and opt-in simllm checks (#98).
- **Persisted CLI records store a rule-pack content hash** ([#7](https://github.com/esploro-group/regulog/issues/7)): `regulog verify --persist` now records the SHA-256 content hash of the resolved regulations in `rule_pack_digests` instead of the rules-file path or pack name, and `regulog replay` reports `rule_pack_digest_drift` (with the stored and current digests) when the rules have changed since the proof was recorded.
- **The four `.claude/skills/` skills have front matter** ([#95](https://github.com/esploro-group/regulog/issues/95)): `name` and a "Use when"
  description, so Claude Code no longer shows only the folder name. `check_plugin.py`
  now checks `.claude/skills/` too, and `regulog-check`'s description says when to use
  it rather than carveout's `carveout-check`. A new advisory CI job (`continue-on-error`)
  runs skillsdbg built from a pinned commit.
- PDF rule extraction keeps the full section reference (for example, `4.12A.1 R`
  instead of `4.12A`) ([#51](https://github.com/esploro-group/regulog/issues/51)).
- **A missing client-profile field no longer decides a verdict**
  ([#52](https://github.com/esploro-group/regulog/issues/52)). `ClientProfile`
  records the fields that were not supplied (`defaulted`), and every verdict lists them
  in `profile_defaults`. When a rule that could fire depends on one (the suitability
  rule on `knowledge_score` for a high-risk product, in `ComplianceVerifier` and the
  `suitability` sample pack), the verdict is `escalated` instead of being computed on
  the default. The server's `client_profile` fields are all optional, and an omitted
  one is reported rather than silently filled. Sample proof records store only the
  supplied profile fields.
- **The verifier fails closed** ([#1](https://github.com/esploro-group/regulog/issues/1)).
  `ComplianceVerifier` no longer releases a request it cannot vouch for: with no
  regulations, an unrecognised product, or a high-risk product with no rule specific
  to it (for example when retrieval missed the crypto rule), the verdict is
  `escalated` and `compliant` is `false`. `on_no_relevant_rule` chooses `escalate`
  (default), `block` or `allow` (the old behaviour). Results record
  `regulations_retrieved` and `regulations_considered`. The LangChain chain now passes
  the regulations it retrieved to the verifier, and the AutoGen and Claude Agent SDK
  default verifiers retrieve from their search tool.
- **`engines_consistent` no longer claims agreement when one engine ran**
  ([#4](https://github.com/esploro-group/regulog/issues/4)). It is `null`/`None`
  unless two or more engines ran; the new `engines_run` lists them. Server and CLI
  output updated.
- **`regulations_cited` lists only the regulations whose rule fired**
  ([#5](https://github.com/esploro-group/regulog/issues/5)). Every regulation
  evaluated is in `regulations_considered`, and each violation and derivation step
  carries `regulation_ids`.

- **`POST /v1/verify` with no rules is rejected with 422**
  ([#2](https://github.com/esploro-group/regulog/issues/2)), for `/v1/verify:batch`
  too, and an empty `rules: []` list counts as no rules. The kernel escalates an empty
  rule set instead of reporting it compliant. The server response now carries
  `verdict`, `regulations_considered`, `regulations_retrieved`, `escalation_required`,
  `escalation_reasons`, `derivation_steps`, `engines_run` and a nullable
  `engines_consistent`.

- **The audit-trail engine's Python fallback no longer returns a fixed verdict**
  ([#3](https://github.com/esploro-group/regulog/issues/3)). Without the Squirrel VM it
  refuses to evaluate: the `ExecutionTrace` is marked `evaluated=False` with no return
  value, `CombinedProof.is_consistent()` is `False` for it, `get_compliance_status()`
  raises, and `GeneratedComplianceProof.execute_with_engines` raises instead of
  reporting a two-engine verdict.

- **Server mtls mode no longer trusts any `X-Client-Cert` header**
  ([#6](https://github.com/esploro-group/regulog/issues/6)). The header is believed only
  from `mtls_trusted_proxies` (required; mtls refuses every request without it), with
  an optional shared proxy secret and certificate fingerprint pinning. The trust
  model is documented in `packages/regulog-server/README.md`.

- **`regulog-core` (Rust): SRF files can be read back again**
  ([#9](https://github.com/esploro-group/regulog/issues/9)). The header (88 bytes)
  no longer fits the old 64-byte slot, so writing it overwrote the start of the first
  rule and every read failed. The header now sits in a fixed 128-byte slot
  (`SRF_HEADER_SIZE`), zero-padded; the writer refuses a header that does not fit and
  the reader decodes only from the slot. Rule data moves to byte 128, so the SRF
  version is now 2 and version 1 files, which were never readable, are rejected with
  `UnsupportedVersion`. The multi-document sections are also read back correctly
  (each lz4 section is now sliced to its own length).

### Framework adapters (verified against the real frameworks)
- **Every adapter is tested end to end against its framework**, offline and with no
  API key: LangChain `create_agent` with `GenericFakeChatModel`, LangGraph compiled
  graphs and `ToolNode`, CrewAI `Crew.kickoff()` with a scripted `BaseLLM`, AutoGen
  `AssistantAgent` with `ReplayChatCompletionClient`, and a real Claude Agent SDK
  client over a scripted CLI transport. Each shows a blocked action citing the rule and
  proof ID, a released one, and fail-closed handling of an unknown product or a
  verifier error. A compatibility matrix is in the README and the integrations docs; a
  new CI workflow re-runs each framework, locked and at its newest release.
- **`ComplianceGate`** (`regulog_integrations.base`) guards an action: the wrapped
  function only runs when regulog releases the call. **`RegulogToolGuard`** does the
  same as a Claude Agent SDK `PreToolUse` hook, and `RegulogMcpServer` now builds a real
  in-process SDK MCP server.
- **AutoGen adapter ported to `autogen-agentchat` 0.4+**; the extra no longer installs
  `pyautogen` 0.10, which has no `autogen` module
  ([#22](https://github.com/esploro-group/regulog/issues/22)).
- Fixed: LangChain `tool.invoke()` raised `TypeError` and the model saw a single
  `kwargs` argument; CrewAI's `ComplianceCrew` never gave its agent the regulog tools;
  `RegulogAgentOptions` forced `model="llama3.3:latest"`, resumed the last
  conversation and auto-accepted edits; `for_demo(max_turns=...)` raised. Every adapter
  now fails closed on a verifier or search error. The integration docs, notebooks and
  `regulog ui` adapter snippets were rewritten against the real APIs and are run by
  tests. See `packages/regulog-integrations/CHANGELOG.md`.

### Added (carveout rule packs as a backend)
- **carveout is the rulebook; regulog is the guard that consults it from inside an agent**
  ([#39](https://github.com/esploro-group/regulog/issues/39)). The new
  `regulog-carveout` package (extra `regulog[carveout]`, Python 3.10+) lets
  `--rules-pack carveout:<pack-id>`, the server's `rules_pack: "carveout:<pack-id>"` and
  `CarveoutVerifier` in any adapter check an agent's action against a carveout pack.
  Verdicts quote the cited provisions verbatim with their SHA-256 and carry carveout's
  `decision_id`, `pack_digest` and facts; `regulog replay` re-runs carveout and checks
  the `decision_id`; `--certify` records a Lean 4 certificate when Lean is installed.
  carveout packs are drafts with no legal review, and both caveats stay visible.
- Facts come from three routes, all recorded as supplied, extracted (by what) or
  unknown: structured facts (`--facts`, `"facts"`, `verify(..., facts=...)`), a
  deterministic extractor for `uk-financial-promotion` and `uk-crypto-promotions`, and an
  optional LLM extractor (`--llm-facts`, labelled unverified). Nothing is defaulted;
  conflicting values become unknown.
- `violation` maps to `blocked`; `escalate` and `not_applicable` map to `escalated` (the
  latter with "pack does not apply; not evidence of compliance"); none is ever released.
- Rule-pack backends: `regulog_core` looks up `<scheme>:<id>` pack references through the
  `regulog.rule_pack_backends` entry-point group, and exits 3 with an install hint when the
  backend is missing. `GET /v1/rule-packs` lists backend packs.
- The launch scenario (an AI adviser's Bitcoin promotion with a £50 bonus, to a UK retail
  client, blocked under FSMA 2000 s21(1)) is step 5 of `regulog demo`, a "backed by
  carveout" scenario in `regulog ui` (`POST /v1/samples/carveout-run`), and
  `examples/finance/carveout_langgraph_promotion.py`.
- The lock now resolves `mcp` 2.x (carveout needs it) and `claude-agent-sdk` 0.2.x, which
  works with it.

### Added (verdict shape)
- `ComplianceResult` gains `verdict` (`released` | `blocked` | `escalated` |
  `refused`), `escalation_reasons`, `derivation_steps`, `audit_trail` and
  `to_dict()`, which emits the stable `regulog.verdict/v1` JSON shape used by
  `regulog verify --json`, the adapters and the server.

### Added (try it, and use it from a coding agent)
- `regulog demo`: an offline tour with no API keys. A blocked and a released
  promotion with derivations and audit trails, a proof record replayed, a LangGraph
  agent's tool call blocked through the LangGraph adapter, a retrieval miss
  escalated, and two engines disagreeing (refused). `--json` emits `regulog.demo/v1`.
- `regulog guide` (and `--json`, `regulog.guide/v1`): commands, inputs, the verdict
  JSON shape, exit codes and an example, for coding agents. Bare `regulog` prints an
  overview.
- `regulog samples`, `regulog verify --sample PACK` and `regulog verify --example ID`.
- `--json` on `doctor`, `version`, `rules`, `scenarios` and `regimes`. Exit codes
  are documented: 0 released, 1 not released, 2 invalid input, 3 component missing.
- `regulog_core.samples`: three sample packs (`crypto-promotions`, `suitability`,
  `fca-conduct`; illustrative paraphrases), eight scenarios and replayable records.
  The first two packs run a Datalog encoding and an independent audit checklist and
  return `refused` when they disagree.
- `regulog ui`: a local web UI (Vue 3 + Tailwind) on 127.0.0.1 covering verify,
  proof records and replay, rules and retrieval, text to rules, the adapters with a
  live LangGraph run, and the OpenAPI docs. The built assets ship inside
  `regulog-server`, so Node is not needed to run it; the `ui` extra of
  `regulog-cli` pulls in the server. CI type-checks and rebuilds the UI and fails
  if the committed build is stale.
- Server: `GET /v1/proofs` lists stored proof records. The `/v1/samples` API that
  backs the UI is mounted only when the UI is enabled.
- Pipeline: public `PDFProcessorAgent.extract_rules_from_text` and
  `LogicSynthesizerAgent.synthesize_template`.
- `AGENTS.md` and `llms.txt` at the repository root; docs pages "Try it in a minute"
  and "Using regulog from a coding agent"; a rewritten CLI reference; screenshots of
  each capability, regenerated from real runs by `scripts/screenshots/generate.py`.
- CI's end-to-end job runs `regulog demo` and checks its JSON.

### Added
- Finance examples: `examples/finance/promotion_gate.py` (block a non-compliant
  cryptoasset promotion before an AI adviser sends it) and
  `examples/finance/langgraph_adviser.py` (LangGraph adapter, no LLM needed).
- Logo, README screenshots and `scripts/screenshots/generate.py` to regenerate them.
- Community files for the public repository: `CODE_OF_CONDUCT.md` (Contributor
  Covenant 2.1), `SECURITY.md`, issue and pull request templates, and this file.
- Ruff configuration in the workspace root.
- CI jobs for the Rust crate (`cargo test`, `cargo clippy`) and for ruff.

### Changed
- Local model routes (#96). Without a key, OllamaAdapter defaults to localhost.
  Key-only configurations retain ollama.com. Set `REGULOG_LLM_MOCK=1` for demos.
  Set `REGULOG_JUDGE_MODEL` or pass a judge model explicitly because the cloud
  default is gone. The judge rejects redirects even for hosted Ollama.
  Local OpenAI-compatible endpoints support keyless access with an explicit model.
- `regulog verify` with no rules now reports `escalated` and exits 1, instead of
  reporting compliant.
- README and docs site rewritten to describe the v0.3 package layout and to state
  plainly what is experimental: the keyword-driven demo verifier, the dual-engine
  path that needs an LLM, the prototype Rust crate, and that no package is on PyPI.
- Docs pages now use the `regulog_*` import paths of the 0.3 workspace.
- Makefile targets now run the uv workspace and the Rust crate.

### Fixed
- `regulog-core` (Rust): test module compiles again; usearch insertion no longer
  segfaults (capacity is reserved before `add`).
- `regulog-pipeline`: four agents referenced `AgentResult` without importing it.
- `scripts/index_regulations.py` imports from `regulog_search`.
- `regulog-runtime` audit output no longer hard-codes `court_defensible`,
  `regulatory_examination_ready` and `mathematical_certainty` as true.

### Removed
- Healthcare examples and other material outside regulated finance.
- Scripts and docs that pointed at code that no longer exists.

## [0.3.0] - 2026-04-30

### Changed
- Split the monolithic package into a uv workspace of independently
  versioned packages: `regulog-core`, `regulog-search`, `regulog-runtime`, `regulog-llm`,
  `regulog-pipeline`, `regulog-integrations`, `regulog-cli`, `regulog-server` and the `regulog`
  meta-package. See each package's `CHANGELOG.md`.
