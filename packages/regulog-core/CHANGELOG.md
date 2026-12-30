# Changelog

All notable changes to `regulog-core` are recorded here. Format: [Keep a Changelog](https://keepachangelog.com/en/1.1.0/), versioning: [SemVer](https://semver.org/spec/v2.0.0.html).

## [Unreleased]

### Added
- `verify_chain(records, *, order_by, genesis=None)` checks records ordered by `seq` (or `evaluated_at`, or the field named by `order_by`) link through `prev_record_sha256`, starting at 64 zeros or `genesis`; it reports `valid`, `tampered` (edited, missing link, out of order, genesis mismatch) or `invalid` (including duplicate order values as `ambiguous order` and records without `record_sha256`), naming the first bad record. Exported from `regulog_core`. (#133)
- `write_proof` adds `record_sha256` to each proof record: the SHA-256 of its canonical JSON (sorted keys, no whitespace, UTF-8) without that field. `verify_record(record)` returns `True` (intact), `False` (edited) or `None` (no hash: written before this change); `record_sha256(record)` computes the hash. `proof_id` is unchanged. (#92)

### Fixed
- The ingestion tour reports a missing `REGULOG_LLM_MODEL` before creating a local model client. (#126)
- The `new_proof_id()` docstring no longer calls the id content-addressable; it is a timestamp plus a random suffix. (#92)
- `Rule.__repr__` formats head and body atoms without each fact's trailing full stop, so `str(rule)` renders valid Datalog with a single trailing period (including empty-body rules) while `Fact.__repr__` keeps its trailing period. (#12)

### Fixed
- The Ollama judge requires an explicit model. Local endpoint handling is shared by the model clients. (#96)
- Judge refusals, provider failures, missing fields and invalid scores or flags now escalate with a reason without stopping other principles. Added fake-provider and optional simllm failure matrices (#98).

## [0.3.0] — 2026-04-30

### Added
- Initial extraction from the monolithic `regulog` package as part of the v1.0 modular workspace rollout.
- `regulog_core` package with `ComplianceVerifier`, `ClientProfile`, `ComplianceResult`, `PythonDatalogBackend`, `Fact`, `Rule`, `DatalogProof`, `DerivationStep`.
- Rule-pack provenance primitives: SHA-256 content hashing, JSON proof persistence, replay verification.
- Entry-point discovery for the `regulog.rule_packs` group.

### Notes
- Released alongside the workspace conversion; the legacy `from regulog import …` paths in the parent `regulog` distribution will continue to work via re-exports until v1.0.
