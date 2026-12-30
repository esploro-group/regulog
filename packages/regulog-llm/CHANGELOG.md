# Changelog

All notable changes to `regulog-llm` are recorded here. Format: [Keep a Changelog](https://keepachangelog.com/en/1.1.0/), versioning: [SemVer](https://semver.org/spec/v2.0.0.html).

## [Unreleased]

### Fixed
- The package overview now describes local and hosted Ollama and opt-in mock mode. (#126)
- Ollama now uses explicit mock mode and reports connection or credential errors. Local OpenAI-compatible proof generation accepts a configured model without a key. (#96)
- Proof generation raises `ModelRefused` with the refusal text and `ModelResponseError` for unusable replies, preserves provider exception types, and accepts responses without usage data (#98).

## [0.3.0] — 2026-04-30

### Added
- Initial extraction from the monolithic `regulog` package as part of the v1.0 modular workspace rollout.
- `regulog_llm.openai.OpenAIProofGenerator` — GPT-4 / GPT-4-turbo dual-engine (Datalog + Squirrel) proof generation.
- `regulog_llm.ollama.OllamaAdapter`, `regulog_llm.ollama.OllamaMessage` — Ollama Cloud chat + tool-calling, with mock mode for demos.
- `regulog_llm.prompts.CompliancePromptBuilder` — structured prompt templates for dual-engine code generation.
- Optional provider extras (`[openai]`, `[ollama]`) — provider SDKs are imported lazily so the base distribution is dependency-light.

### Notes
- Released alongside the workspace conversion; the legacy `from regulog.llm import …` paths in the parent `regulog` distribution will continue to work via re-exports until v1.0.
- Concrete generators in this package satisfy the `regulog_runtime.LLMProofGenerator` contract.
