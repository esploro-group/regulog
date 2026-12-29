# regulog-llm

> LLM provider adapters and prompt builders for [regulog](https://github.com/esploro-group/regulog). Concrete generators that satisfy the `regulog-runtime` LLM proof contract.

`regulog-llm` houses the LLM-facing pieces of regulog: the `OpenAIProofGenerator` (GPT-4 driven Datalog + Squirrel proof generation), the `OllamaAdapter` (local or hosted Ollama chat / tool-calling), and the `CompliancePromptBuilder` that turns a `ProofGenerationContext` into a structured dual-engine prompt.

The provider SDKs are **optional extras** — install only the adapter you need. The package itself depends on `regulog-core` and `regulog-runtime` (for the abstract `LLMProofGenerator` contract and the `GeneratedComplianceProof` containers).

## Install

> **Not yet on PyPI.** Install from a source checkout: `uv sync --all-packages`
> at the repo root, or `pip install -e packages/regulog-llm`. The `pip install` lines
> below show the intended package and extras names.

```bash
# Just the prompt builders + interfaces (no provider SDK)
pip install regulog-llm

# With OpenAI
pip install "regulog-llm[openai]"

# With Ollama
pip install "regulog-llm[ollama]"
```

## Quick start — OpenAI

```python
from regulog_llm import OpenAIProofGenerator
from regulog_runtime import ProofGenerationContext

generator = OpenAIProofGenerator(model="gpt-4-turbo-preview")

context = ProofGenerationContext(
    scenario={"product": "cryptocurrency", "amount": 50000},
    regulations=[{"id": "COBS_10_2_1R", "text": "..."}],
    client_profile={"client_id": "C1", "knowledge_scores": {"cryptocurrency": 2}},
)

proof = await generator.generate_proof(context)
print(proof.datalog_code.rules)
print(proof.squirrel_code.code)
```

## Failure handling

`OpenAIProofGenerator.generate_proof()` raises `ModelRefused` when a response
contains a refusal; its `refusal` attribute keeps the provider's text. Empty,
incomplete or unparseable replies raise `ModelResponseError`, with the parsing
error as the cause where applicable. Both errors are exported from `regulog_llm`
and inherit from `RuntimeError`. SDK errors such as `RateLimitError`,
`APITimeoutError` and `InternalServerError` propagate unchanged so callers can
apply a retry policy by error type. A response without token usage can still
produce a proof; `get_token_usage()` then returns `None`.

## Quick start — Ollama

```python
from regulog_llm import OllamaAdapter

adapter = OllamaAdapter()  # localhost by default without a key. Use mock_mode=True for demos.
response = await adapter.chat(
    messages=[{"role": "user", "content": "Verify FCA suitability"}],
    tools=[...],
)
print(response.content, response.tool_calls)
```

## What's in scope vs out of scope

**In scope (`regulog-llm`):**
- `OpenAIProofGenerator` — GPT-4 / GPT-4-turbo proof generation
- `OllamaAdapter`, `OllamaMessage` — local or hosted Ollama chat + tool calling, mock mode for demos
- `CompliancePromptBuilder` — dual-engine (Datalog + Squirrel) prompt templates

**Out of scope** — install the relevant sibling package:
- Verification kernel, proof types → `regulog-core`
- Engine ABCs, Soufflé / Squirrel concrete engines, `LLMProofGenerator` contract → `regulog-runtime`
- Retrieval / semantic search → `regulog-search`
- PDF ingestion + agent pipeline → `regulog-pipeline`
- LangChain / LangGraph / CrewAI / AutoGen / Claude SDK adapters → `regulog-integrations`

## License

Dual-licensed under MIT or Apache 2.0 — your choice.
