# Installation

regulog packages are not on PyPI yet. The repository root is a uv workspace,
not an installable Python package. Use a source checkout; a pip install of the
repository root cannot build it, and installing only an adapter subdirectory
with pip cannot resolve the unpublished sibling packages.

## Requirements

- [uv](https://docs.astral.sh/uv/) and a regulog source checkout
- Python 3.9+ for the verification core; Python 3.12 for the adapter CI matrix
- PydanticAI, AutoGen and Claude Agent SDK extras need Python 3.10+;
  Microsoft Agent Framework needs Python 3.11+

Run the commands below from the repository root. `--frozen` uses its `uv.lock`
and `uv sync` creates `.venv`. Use `uv run --no-sync python your_script.py` to
run code in that environment without changing the selected extras.

## Basic installation

The verification kernel needs no retrieval or ML packages:

```bash
uv sync --frozen --package regulog-core
```

## Installation options

### With framework integrations

Choose one framework extra. For example, to install PydanticAI:

```bash
uv sync --frozen --package regulog-integrations --extra pydantic-ai
```

Replace `pydantic-ai` with `langchain`, `langgraph`, `crewai`, `autogen`, `claude`,
`agent-framework` or `adk`, or use `all` for every framework. Repeat `--extra` to
select several. The [adapter pages](../integrations/index.md) describe each API.

The base adapter install needs `regulog-core`, Pydantic and structlog. The
PydanticAI extra adds `pydantic-ai-slim`, without torch, transformers or spaCy.
Gates and verification tools can use supplied rules without retrieval.

### Optional retrieval

The `search` extra adds `regulog-search` with its ML dependencies, including
torch, transformers, sentence-transformers and spaCy. Select it alongside your
framework for the bundled retrieval tools and workflows:

```bash
uv sync --frozen --package regulog-integrations --extra pydantic-ai --extra search
```

This extra is also needed by the default retrievers in `compliance_tools`,
`RegulogMcpServer`, `ComplianceCrew` and the compliance graph. A custom
`search_tool` can be passed without installing `regulog-search`.
The `all` extra selects every framework; retrieval remains a separate choice.

### A separate environment

For a fresh environment that resolves current framework versions, explicitly
install both local packages so the installer can resolve `regulog-core`:

```bash
uv venv
uv pip install -e packages/regulog-core -e "packages/regulog-integrations[pydantic-ai]"
```

Use this route as an alternative to workspace sync. Plain pip also needs both
local directories explicitly supplied in an activated virtual environment.

For retrieval with this route, also include `-e packages/regulog-search` and
select `packages/regulog-integrations[pydantic-ai,search]`.
The CI installation job checks the workspace command and the `uv pip` command
in separate fresh environments and asserts that no retrieval or ML packages
are installed before adding test tools. Remote VCS installation is not covered
by that check.

## Development installation

For the whole workspace, including retrieval and all framework extras:

```bash
uv sync --all-packages --all-extras
```

This is the contributor environment, with optional dependencies included. See
the checkout's `CONTRIBUTING.md` for the repository checks.

## Verify installation

For the PydanticAI route:

```bash
uv run --no-sync python -c "from regulog_integrations.pydantic_ai import RegulogComplianceTool; print(RegulogComplianceTool().as_tool().name)"
```

This checks that the framework tool can be constructed; it does not contact a
model provider. For a complete CLI installation and offline tour, see
[Try it in a minute](try-it.md).

## Next steps

- [Quick Start](quickstart.md)
- [First Verification](first-verification.md)
