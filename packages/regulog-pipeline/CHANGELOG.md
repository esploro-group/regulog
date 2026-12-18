# Changelog

All notable changes to `regulog-pipeline` are recorded here.

## [Unreleased]

### Fixed
- Preserve lettered FCA section numbers and rule types in PDF extraction without
  taking the first letter of the next word as a rule type. (#51)
- Stop ingestion with `PDFExtractionError` instead of extracting rules from sample text when a PDF is missing, invalid or has no extractable text. (#50)

## [0.3.0] — Phase 3 extraction

### Added
- Initial extraction from monolithic `regulog` package.
- `regulog_pipeline.agents` — `BaseRegulogAgent`, `PDFProcessorAgent`,
  `RuleAggregatorAgent`, `ConflictResolverAgent`, `LogicSynthesizerAgent`,
  `QualityEvaluatorAgent`, plus the legacy `PDFAnalysisAgent`.
- `regulog_pipeline.objects` — `SquirrelVerificationObject`,
  `RuleExtractionObject`, `AggregatedRulesObject`, `ResolvedRulesObject`,
  `DatalogRulesObject` (was `regulog.squirrel`).
- `regulog_pipeline.coordinator` — `DocumentSetProcessor`, `SourceDocument`,
  `DocumentSetMetadata`, `DocumentSetProcessingResult`.
- DSPy is optional (`pip install regulog-pipeline[dspy]`); a stub layer in
  `agents._dspy_compat` keeps imports working without it.

### Changed
- Imports rewritten to `regulog_pipeline.*` and `regulog_core` / `regulog_search`.
- LLM-driven generation paths import `regulog_llm` lazily; the deterministic
  pipeline runs without an LLM provider.
