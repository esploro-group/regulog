# regulog-server

FastAPI request-path service for the regulog compliance toolkit.

`regulog-server` is the production HTTP front-end for [`regulog-core`](../regulog-core).
It exposes the verification kernel as a REST API designed for inline,
cryptoasset-style compliance checks at sub-10 millisecond p50 latency. The
request path is deterministic — no LLM, no PDF parsing, no embedding lookup
unless explicitly enabled — and the result is a content-addressable proof
record that can be replayed long after the verdict was emitted.

## Installation

> **Not yet on PyPI.** Install from a source checkout: `uv sync --all-packages`
> at the repo root, or `pip install -e packages/regulog-server`. The `pip install` lines
> below show the intended package and extras names.

```bash
pip install regulog-server                     # FastAPI + filesystem proof store
pip install "regulog-server[s3]"               # add S3 proof persistence
pip install "regulog-server[postgres]"         # add Postgres proof persistence
pip install "regulog-server[tracing]"          # add OpenTelemetry instrumentation
```

## Running

```bash
regulog-server --host 0.0.0.0 --port 8080
# or:
python -m regulog_server --port 8080
```

Environment variables (all prefixed `REGULOG_SERVER_`):

| Variable | Default | Purpose |
| --- | --- | --- |
| `REGULOG_SERVER_BIND_HOST` | `0.0.0.0` | Bind address |
| `REGULOG_SERVER_BIND_PORT` | `8080` | Bind port |
| `REGULOG_SERVER_LOG_LEVEL` | `INFO` | Logging level |
| `REGULOG_SERVER_LOG_FORMAT` | `json` | `json` or `text` |
| `REGULOG_SERVER_PROOF_STORE` | `fs:///tmp/regulog/proofs` | `fs://`, `s3://`, or `postgres://` URL |
| `REGULOG_SERVER_PERSIST_PROOFS` | `true` | Default for unspecified `persist` flags |
| `REGULOG_SERVER_BATCH_CONCURRENCY` | `16` | Bound for `asyncio.gather` in batch endpoint |
| `REGULOG_SERVER_AUTH_MODE` | `none` | `none`, `bearer`, `mtls`, or `api_keys` |
| `REGULOG_SERVER_AUTH_TOKEN` | `None` | Required when `auth_mode=bearer` |
| `REGULOG_SERVER_MTLS_TRUSTED_PROXIES` | `[]` | Required when `auth_mode=mtls`: proxy IPs/CIDRs (JSON list) whose `X-Client-Cert` is believed |
| `REGULOG_SERVER_MTLS_PROXY_SECRET` | `None` | Optional shared secret the proxy sends in `X-Regulog-Proxy-Secret` |
| `REGULOG_SERVER_MTLS_ALLOWED_FINGERPRINTS` | `[]` | Optional SHA-256 fingerprints of client certificates to admit (JSON list) |
| `REGULOG_SERVER_API_KEYS` | `[]` | `auth_mode=api_keys`: JSON list of `{client_id, key_sha256, scopes}` |
| `REGULOG_SERVER_API_KEYS_FILE` | `None` | `auth_mode=api_keys`: path to a JSON file of keys (combined with `API_KEYS`) |
| `REGULOG_SERVER_PROTECT_METRICS` | `false` | Require credentials for `/v1/metrics` (in `api_keys` mode, the `metrics:read` scope) |
| `REGULOG_SERVER_ALLOW_EMPTY_PACK_SET` | `false` | Allow `/v1/readyz` to return 200 with no installed packs |
| `REGULOG_SERVER_CORS_ORIGINS` | `[]` | Permitted origins (JSON list) |

## Authentication and the mtls trust model

`auth_mode=none` (the default) admits every caller: run it only on a trusted
network or behind your own authenticating proxy.

In `auth_mode=mtls`, TLS with client certificates terminates at your reverse
proxy, which forwards the verified certificate in `X-Client-Cert`. The server
cannot see the TLS handshake, so the header is only as trustworthy as the hop
that set it:

- The header is accepted only when the TCP peer is in
  `REGULOG_SERVER_MTLS_TRUSTED_PROXIES`. With that list empty, mtls mode refuses
  every request (500, misconfigured).
- Optionally, require a shared secret from the proxy
  (`REGULOG_SERVER_MTLS_PROXY_SECRET`, sent as `X-Regulog-Proxy-Secret`) and pin
  client certificates by SHA-256 fingerprint
  (`REGULOG_SERVER_MTLS_ALLOWED_FINGERPRINTS`; the header must carry the PEM, URL-encoded
  is fine, as with nginx `$ssl_client_escaped_cert`).
- The proxy must strip any `X-Client-Cert` sent by the client, and the server port
  must not be reachable except through the proxy.

Health endpoints stay public in every mode. `/v1/metrics` is public too unless
`REGULOG_SERVER_PROTECT_METRICS=true`, which makes it need the bearer token, the
client certificate, or (in `api_keys` mode) a key with the `metrics:read` scope.
It has no effect with `auth_mode=none`.

## Several clients: `auth_mode=api_keys`

When several desks or products share one server, give each its own API key with
only the scopes it needs. Each client sends its key as
`Authorization: Bearer <key>`. The server stores only the SHA-256 digest of each
key, never the key itself.

| Scope | Lets the client |
| --- | --- |
| `verify` | `POST /v1/verify`, `POST /v1/verify:batch` (and the `/v1/samples` verify, ingest and run routes) |
| `proofs:read` | `GET /v1/proofs`, `GET /v1/proofs/{id}` for its own proofs |
| `proofs:replay` | `POST /v1/proofs/{id}/replay` (and `/v1/samples/proofs/{id}/replay`) for its own proofs |
| `rule-packs:read` | `GET /v1/rule-packs`, `GET /v1/rule-packs/{id}`, `GET /v1/regimes`, `GET /v1/samples...` |
| `metrics:read` | `GET /v1/metrics`, when `PROTECT_METRICS` is on |
| `admin` | Everything above, for every client's proofs (for an auditor or operator) |

1. Make a random key for each client and hash it:

   ```bash
   KEY=$(python -c "import secrets; print(secrets.token_urlsafe(32))")
   printf %s "$KEY" | sha256sum    # or: regulog_server.middleware.auth.hash_api_key(KEY)
   ```

2. Give the key to the client over a secure channel and put only the digest in
   a keys file (or in `REGULOG_SERVER_API_KEYS` as the same JSON list):

   ```json
   {"keys": [
     {"client_id": "equities-desk", "key_sha256": "<64 hex chars>",
      "scopes": ["verify", "proofs:read", "proofs:replay", "rule-packs:read"]},
     {"client_id": "crypto-app", "key_sha256": "<64 hex chars>", "scopes": ["verify"]},
     {"client_id": "compliance-audit", "key_sha256": "<64 hex chars>", "scopes": ["admin"]},
     {"client_id": "prometheus", "key_sha256": "<64 hex chars>", "scopes": ["metrics:read"]}
   ]}
   ```

3. Start the server:

   ```bash
   REGULOG_SERVER_AUTH_MODE=api_keys \
   REGULOG_SERVER_API_KEYS_FILE=/etc/regulog/keys.json \
   REGULOG_SERVER_PROTECT_METRICS=true \
   python -m regulog_server
   ```

How it behaves:

- No key, or a key that matches no digest: **401**. A known key without the
  route's scope: **403**. The scope check comes before any proof lookup.
- A proof stored by a client is stamped with its `client_id` (the
  `owner_client_id` field of the record). Only that client, or an `admin` key,
  can read, list or replay it; to anyone else it is a **404**, the same as a
  proof that does not exist. Proofs made before `api_keys` mode was turned on
  have no owner and are visible to `admin` keys only.
- `GET /v1/proofs` for a non-admin client filters the 500 most recent records
  down to its own, so a client whose proofs are older than that sees fewer.
- A malformed keys file, an unknown scope, a bad digest or a duplicated
  `client_id` or digest stops the server at start-up. With no keys at all,
  every protected request gets 500 (misconfigured).
- Paths without a scope of their own, such as the local UI's static files,
  need any valid key.
- To rotate a key, add the new digest under a new `client_id`, move the client
  over, then remove the old entry and restart. Revoking is removing the entry
  and restarting.

Threat model, briefly. API keys protect against callers that can reach the port
but hold no key, and keep clients that share a server apart: one client cannot
see or replay another's proofs, or call routes outside its scopes. The digests
are compared with `hmac.compare_digest` against every configured entry, so
response timing does not reveal how close a guess was. The keys file holds
only digests, so reading it does not give an attacker a working key (use long
random keys, since a short one could be guessed from its digest). Keys are
bearer secrets: anyone holding one acts as that client, so serve the API over
TLS (at a reverse proxy) and keep keys out of logs and URLs. Anyone who can
write to the proof store, or edit the keys file or environment, is outside
this model. `admin` keys see every client's proofs; give them out sparingly.
There are no per-client rate limits. OIDC/JWT is not supported yet; put an
authenticating proxy in front if you need single sign-on.

## Endpoints

| Method | Path | Purpose |
| --- | --- | --- |
| `POST` | `/v1/verify` | Single verification |
| `POST` | `/v1/verify:batch` | Concurrent batch verification |
| `GET`  | `/v1/proofs/{id}` | Fetch a stored proof record |
| `POST` | `/v1/proofs/{id}/replay` | Re-evaluate a stored proof and compare verdicts |
| `GET`  | `/v1/rule-packs` | List entry-point-discoverable rule packs |
| `GET`  | `/v1/rule-packs/{id}` | Pack metadata + (truncated) rule list |
| `GET`  | `/v1/regimes` | Jurisdictions / authorities across installed packs |
| `GET`  | `/v1/healthz` | Liveness |
| `GET`  | `/v1/readyz` | Readiness — packs discoverable + proof store reachable |
| `GET`  | `/v1/metrics` | Prometheus exposition |

OpenAPI spec is served at `/openapi.json`.

## Architecture invariants

- **No LLM in the request path.** Proof generation and PDF ingestion are batch
  / offline workers, not part of `regulog-server`.
- **Async-first.** Every endpoint is `async`; verification runs cooperatively.
- **Pluggable proof persistence.** `FileSystemProofStore`, `S3ProofStore`, and
  `PostgresProofStore` all conform to the `ProofStore` ABC in
  `regulog_server.storage.proofs`.
- **Lightweight boot.** `regulog_server.app.create_app()` is importable in well
  under 500 ms — no eager LLM clients, no embedding model loads, no rule-pack
  factory invocations until a request asks for one.

## Programmatic use

```python
from regulog_server.app import create_app
from regulog_server.settings import ServerSettings

app = create_app(ServerSettings(persist_proofs=False))
# pass `app` to uvicorn, or to httpx.AsyncClient for in-process testing
```

## License

Dual-licensed: MIT OR Apache-2.0. See [`../../LICENSE`](../../LICENSE) for the
project-wide license texts.
