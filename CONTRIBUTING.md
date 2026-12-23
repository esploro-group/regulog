# Contributing to regulog

Thanks for your interest in regulog. This guide explains how to set up a
development environment, run the checks CI runs, and send a change.

By taking part you agree to follow our [Code of Conduct](CODE_OF_CONDUCT.md).
Please report security issues privately as described in [SECURITY.md](SECURITY.md),
not in public issues.

## Before you start

regulog is experimental (see the Status section of the [README](README.md)). Bug
reports, test cases, documentation fixes and small, focused pull requests are the
most useful contributions. For larger changes, such as a new engine, a new
framework adapter or a change to the proof format, please open an issue first so we
can agree on the approach.

## Development environment

You need:

- Python 3.9 or newer
- [uv](https://docs.astral.sh/uv/)
- Optional: a stable Rust toolchain for the `regulog-core/` crate
- Optional: [Soufflé](https://souffle-lang.github.io/) and the Squirrel VM. Tests
  that need them skip when they are missing.

```bash
git clone https://github.com/esploro-group/regulog
cd regulog
uv sync --all-packages --all-extras
```

This installs every package under `packages/` in editable mode into `.venv/`.

## Repository layout

| Path | What lives there |
| --- | --- |
| `packages/<name>/src/<import_name>/` | Source for each Python package |
| `packages/<name>/tests/` | Tests for that package |
| `packages/<name>/CHANGELOG.md` | Per-package changelog |
| `ui/` | Web UI source (Vue 3 + TypeScript + Tailwind); see [Web UI](#web-ui) |
| `regulog-core/` | Experimental Rust crate (not used by the Python packages) |
| `documentation/` | mkdocs site published at <https://esploro-group.github.io/regulog/> |
| `docs/` | Design notes and worked examples |
| `examples/` | Sample regulations and notebooks |
| `scripts/screenshots/` | Regenerates the README and docs screenshots from real runs |
| `.claude/skills/` | Claude Code skill definitions used by `RegulogAgentOptions` |

## Running the checks

CI runs the same commands as the Makefile:

```bash
make test-python   # pytest for each package
make test-rust     # cargo test -p regulog-core --no-default-features
make lint          # ruff check + cargo clippy -D warnings
make docs          # mkdocs build --strict
```

To work on one package:

```bash
uv run pytest packages/regulog-core/tests -v
uv run pytest packages/regulog-core/tests/test_backend.py -k derivation -v
```

Tests marked `integration` or `slow` can be selected with `-m`. Tests that need an
`OPENAI_API_KEY`, Soufflé, Squirrel or AutoGen skip themselves when those are not
available. No test should need network access or a paid API key to pass.

### Optional model failure matrix

The unit tests use fake providers and need no server or API key. To exercise the
HTTP paths for #98, optionally start simllm v0.2.1 with its bundled CI profiles
and this repository's canned responses. simllm is a separate test tool, never a
regulog dependency. From the repository root, with the release archive extracted:

```bash
simllm serve --config /path/to/simllm/examples/simllm.ci.yaml \
  --fixtures "$PWD/packages/regulog-core/tests/fixtures/simllm/failures.json" \
  --listen 127.0.0.1:8080
```

In another terminal, with `requests`, the `openai` extra and `regulog-llm` installed:

```bash
REGULOG_SIMLLM_URL=http://127.0.0.1:8080 \
  uv run pytest packages/regulog-core/tests/test_simllm.py -v
```

The module skips unless `REGULOG_SIMLLM_URL` is set. Use the server root URL,
without `/v1`. A compatible mock server can substitute for simllm if it serves
the same responses for the model names and request markers in these tests.
The fixtures cover valid verdicts, empty JSON, refusal, invalid JSON, free text,
empty content and a string escalation flag. The `always-429`, `always-500`,
`timeout` and `slow` profiles cover HTTP failures and client timeouts. The
`timeout` profile returns HTTP 504; `slow` tests a short client deadline. SDK
retries are disabled in these tests. Judge checks run at thresholds 0.4 and 0.6,
with a valid high-confidence reply as a positive control. Proof checks verify
refusal text and provider exception types. Connection aborts are covered by the
unit fakes; the CI `aborts` profile targets streaming, which these calls do not use.

## Web UI

`regulog ui` serves a Vue 3 + Tailwind app from
`packages/regulog-server/src/regulog_server/ui/static/`. The built files are committed,
so Python users never need Node. To work on the UI you need Node 22 (what CI uses):

```bash
uv run regulog ui --no-browser --port 8765   # terminal 1: the Python API
cd ui && npm ci && npm run dev               # terminal 2: Vite dev server, proxies /v1 to :8765
```

Before you commit:

```bash
cd ui
npm run typecheck   # vue-tsc
npm run build       # rewrites packages/regulog-server/src/regulog_server/ui/static/
```

Commit the rebuilt `static/` directory with your source change. CI rebuilds it and fails
if the committed build is stale. Keep the UI dependency-light (no router or state
library), keep it talking only to `/v1/samples` and `/v1/proofs`, and never let the
browser send a file path. The UI's API is tested with FastAPI's TestClient in
`packages/regulog-server/tests/test_ui_api.py`.

To refresh the screenshots after a visible change, run
`uv run python scripts/screenshots/generate.py` (it needs a headless Chromium; see the
script's docstring).
The README's banner, demo output and Claude Code session card live in
`documentation/docs/assets/readme/`; regenerate the demo and session images with
`uv run python scripts/readme_assets.py` (the banners are hand-written SVG).

## Making a change

1. Fork the repository and create a branch from `main`.
2. Make your change, with tests. Bug fixes should include a test that fails
   without the fix.
3. Run `make lint` and the tests for the packages you touched.
4. If you changed user-facing behaviour, update the relevant docs page in
   `documentation/docs/` and add an entry under "Unreleased" in the package's
   `CHANGELOG.md`.
5. Open a pull request and fill in the template.

### Style

- Python: follow the ruff configuration in the root `pyproject.toml` (line length
  100). Add type hints to new public functions.
- Rust: `cargo fmt` and `cargo clippy -- -D warnings`.
- Keep packages independent. `regulog-core` must not depend on any other workspace
  member or on ML libraries.
- Write commit messages in the imperative mood ("Add X", "Fix Y"), with a short
  summary line and a body explaining why.

### Claims in docs and code

regulog is about evidence, so please keep descriptions accurate. Do not describe a
verdict as legally binding, "court-ready" or "certain". Say what was checked
against which rules, and point out anything that is heuristic, mocked or
incomplete.

## Credit, and getting hired

- Every merged pull request puts you on this project's contributor wall and the [org wall](https://github.com/esploro-group), and you are credited by GitHub handle in the release notes.
- An [`integration` issue](https://github.com/search?q=org%3Aesploro-group+is%3Aissue+is%3Aopen+label%3Aintegration&type=issues) credits you on the walls of both projects it connects, and a no-code [`listing` issue](https://github.com/search?q=org%3Aesploro-group+is%3Aissue+is%3Aopen+label%3Alisting&type=issues) credits you once the list merges your entry. See [ways to contribute](https://github.com/esploro-group/.github/blob/main/notes/contributing-paths.md).
- Once you have a merged contribution, a complete GitHub profile and your own profile picture, add yourself to **[Esploro talent](https://github.com/esploro-group/talent)**, the hub where organisations find people for the new era of financial work. Your page links your merged pull requests as proof of work.

Contributions stay volunteer. Esploro doesn't broker work or take fees; organisations contact you directly.

## Licensing of contributions

regulog is dual-licensed under MIT or Apache-2.0. Unless you state otherwise, any
contribution you intentionally submit for inclusion is dual-licensed under the same
terms, with no additional terms or conditions.
