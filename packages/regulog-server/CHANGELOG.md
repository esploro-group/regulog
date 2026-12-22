# Changelog

All notable changes to `regulog-server` are recorded here.

## [Unreleased]

### Added
- `auth_mode=api_keys`: per-client API keys, configured as SHA-256 digests via
  `REGULOG_SERVER_API_KEYS` (JSON) and/or `REGULOG_SERVER_API_KEYS_FILE`, each
  with a `client_id` and scopes (`verify`, `proofs:read`, `proofs:replay`,
  `rule-packs:read`, `metrics:read`, `admin`). Scopes are enforced per route
  (missing or unknown key 401, missing scope 403). Proofs are stamped with
  `owner_client_id` and only their owner or an `admin` key can list, read or
  replay them. `REGULOG_SERVER_PROTECT_METRICS` puts `/v1/metrics` behind auth.
  `none`, `bearer` and `mtls` behave as before
  ([#46](https://github.com/esploro-group/regulog/issues/46)).

### Fixed
- Restricted `ClientProfileModel.risk_tolerance` to `Literal["low", "medium", "high"]`
  so invalid risk tolerance values are rejected with HTTP 422 and the enum is
  advertised in the generated OpenAPI schema ([#16](https://github.com/esploro-group/regulog/issues/16)).

## [0.3.0] - 2026-04-29

Initial extraction as part of the Phase 5 modular workspace rollout.

### Added
- FastAPI app factory `regulog_server.app.create_app()` and console script
  `regulog-server` (`regulog_server.__main__:main`) wrapping `uvicorn`.
- `POST /v1/verify` and `POST /v1/verify:batch` endpoints backed by
  `regulog_core.ComplianceVerifier`. Batch is fan-out via `asyncio.gather`
  bounded by `settings.batch_concurrency`.
- `GET /v1/proofs/{id}` and `POST /v1/proofs/{id}/replay` endpoints with
  digest + verdict comparison against the persisted record.
- `GET /v1/rule-packs`, `GET /v1/rule-packs/{id}`, and `GET /v1/regimes`
  endpoints over `regulog_core.discover_rule_packs()`.
- `GET /v1/healthz`, `GET /v1/readyz`, and `GET /v1/metrics` operational
  endpoints with Prometheus exposition (`regulog_verify_requests_total`,
  `regulog_verify_duration_seconds`, `regulog_proof_store_operations_total`).
- Pluggable `ProofStore` ABC with `FileSystemProofStore`, `S3ProofStore`
  (extras: `[s3]`), and `PostgresProofStore` (extras: `[postgres]`)
  implementations selected by `REGULOG_SERVER_PROOF_STORE` URL.
- `pydantic-settings`-driven configuration namespaced `REGULOG_SERVER_*`.
- Bearer-token auth + reverse-proxy mTLS hooks; OpenTelemetry middleware
  that no-ops when `[tracing]` is not installed.
