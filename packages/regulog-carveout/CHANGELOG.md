# Changelog

All notable changes to `regulog-carveout` are recorded here. Format: [Keep a Changelog](https://keepachangelog.com/en/1.1.0/), versioning: [SemVer](https://semver.org/spec/v2.0.0.html).

## [Unreleased]

### Fixed
- Expose carveout decision IDs, pack digests and fact provenance to every framework adapter, including released verdicts, through `CarveoutComplianceResult.extensions()` (#59).
- The optional LLM fact extractor rejects refused, empty, malformed and failed model replies, records the reason, and contributes no facts from them (#98).

### Added
- First version ([#39](https://github.com/esploro-group/regulog/issues/39)):
  `CarveoutVerifier` (a drop-in for `ComplianceVerifier`), the `carveout` rule-pack backend
  (`carveout:<pack-id>`), the verdict mapping with verbatim provision citations, fact
  provenance (supplied, extracted, conflicting, unknown), the `regulog.uk-promotion/v1`
  extractor, an optional LLM extractor, proof records that replay to the same `decision_id`,
  optional Lean certification, and the launch scenario in `regulog_carveout.hero`.
