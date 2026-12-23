# Installation

!!! warning "Not on PyPI yet"
    No regulog package has been published to PyPI, so the `pip install` commands on this page
    do not work yet. Until the first release, install from a checkout:

    ```bash
    git clone https://github.com/esploro-group/regulog && cd regulog
    uv sync --all-packages --all-extras
    uv run regulog demo
    ```

    [Try it in a minute](try-it.md) walks through the same steps.

This guide covers installing regulog for both users and developers.

---

## Requirements

- Python 3.9 or higher
- pip or pipx for installation
- (Optional) Rust toolchain for native extensions

---

## Quick Install

Install regulog using pip:

```bash
pip install regulog
```

---

## Installation Options

### Basic Installation

For basic Python-only functionality:

```bash
pip install regulog
```

### With Framework Integrations

Install with specific framework support:

=== "LangChain"

    ```bash
    pip install "regulog-integrations[langchain]"
    ```

=== "LangGraph"

    ```bash
    pip install "regulog-integrations[langgraph]"
    ```

=== "CrewAI"

    ```bash
    pip install "regulog-integrations[crewai]"
    ```

=== "AutoGen"

    ```bash
    pip install "regulog-integrations[autogen]"
    ```

=== "Claude Agent SDK"

    ```bash
    pip install "regulog-integrations[claude]"
    ```

=== "PydanticAI"

    ```bash
    pip install "regulog-integrations[pydantic-ai]"
    ```

=== "All Integrations"

    ```bash
    pip install "regulog-integrations[all]"
    ```

---

## Development Installation

For contributing or development work:

```bash
# Clone the repository
git clone https://github.com/esploro-group/regulog.git
cd regulog

# Create virtual environment
python -m venv venv
source venv/bin/activate  # Linux/Mac
# or: .\venv\Scripts\activate  # Windows

# Install in development mode
pip install -e ".[dev,all]"
```

---

## Building with Rust Core

regulog includes optional Rust extensions for high-performance vector operations. To build with Rust:

```bash
# Install Rust (if not already installed)
curl --proto '=https' --tlsv1.2 -sSf https://sh.rustup.rs | sh

# Build the Rust extension
cd regulog-core
cargo build --release

# Install with maturin
pip install maturin
maturin develop --release
```

---

## Verify Installation

Test that regulog is installed correctly:

```python
import regulog
print(regulog.get_version())

# Check engine availability
from regulog import RegulogEngine
engine = RegulogEngine()
stats = engine.get_stats()
print(f"Rust core available: {stats['rust_core_available']}")
```

---

## Dependencies

regulog's core dependencies include:

| Package | Purpose |
|---------|---------|
| `zvec` | Vector storage and search |
| `sentence-transformers` | Embeddings (`all-MiniLM-L6-v2` by default) |
| `transformers`, `torch` | Model runtime for embeddings |
| `pdfplumber`, `pypdf2` | PDF extraction |
| `spacy` | Concept extraction for the predicate-signature index |
| `pydantic` | Type-safe configuration and data shapes |
| `structlog`, `rich` | Structured logging and pretty-printed CLI output |

Optional extras add framework adapters and LLM providers — see [Installation Options](#installation-options) above and `pyproject.toml` for the full matrix.

!!! note "Heavy Dependencies"
    regulog pulls `torch`, `transformers`, and `sentence-transformers` for embeddings.
    The verification core (`ComplianceVerifier`, `PythonDatalogBackend`) works without
    them when you supply pre-loaded regulations and skip the embedding-based search —
    the keyword-fallback path in `ZVectorSearchTool` is fully functional in that mode.

---

## Next Steps

- [Quick Start](quickstart.md) - Get started in 5 minutes
- [First Verification](first-verification.md) - Run your first compliance check
