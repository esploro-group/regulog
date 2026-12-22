"""Runtime configuration for ``regulog-server``.

All settings are namespaced ``REGULOG_SERVER_*`` to keep the server's environment
contract distinct from sibling packages (``regulog-cli`` uses ``REGULOG_*``). The
model validates eagerly at boot; an invalid env value fails the process before
the FastAPI app accepts traffic.

The defaults are deliberately conservative:

* ``proof_store`` points to ``/tmp`` — fine for local development, **not** for
  production. Set ``REGULOG_SERVER_PROOF_STORE=s3://...`` or ``postgres://...``
  in any environment that retains data across restarts.
* ``auth_mode=none`` — the server trusts every caller. In production the
  expectation is either bearer-token auth (``auth_mode=bearer``) or terminating
  mTLS at the reverse proxy and forwarding ``X-Client-Cert``
  (``auth_mode=mtls``). In mtls mode the header is only trusted from the
  addresses in ``mtls_trusted_proxies``; optionally also require a shared
  proxy secret and pin certificate fingerprints.
* ``auth_mode=api_keys`` — several clients, each with its own API key (stored
  only as a SHA-256 hash), a client id and a set of scopes. Stored proofs are
  scoped to the client that created them. See ``api_keys`` below and the
  package README.
* ``protect_metrics=False`` — ``/v1/metrics`` stays public unless this is on.
* ``batch_concurrency=16`` — bounds fan-out in ``/v1/verify:batch`` to avoid
  unbounded thread / event-loop pressure.
"""

from __future__ import annotations

import re
from typing import List, Optional

from pydantic import BaseModel, ConfigDict, Field, field_validator
from pydantic_settings import BaseSettings, SettingsConfigDict


#: Scopes an API key can carry in ``auth_mode=api_keys``. ``admin`` implies
#: every other scope and lets the key read and replay every client's proofs.
API_KEY_SCOPES: frozenset[str] = frozenset({
    "verify",
    "proofs:read",
    "proofs:replay",
    "rule-packs:read",
    "metrics:read",
    "admin",
})

_CLIENT_ID_RE = re.compile(r"^[A-Za-z0-9_.:@\-]{1,128}$")
_SHA256_RE = re.compile(r"^[0-9a-f]{64}$")


class ApiKeyEntry(BaseModel):
    """One client credential for ``auth_mode=api_keys``.

    Only the SHA-256 hex digest of the key is configured; the key itself never
    has to be stored on the server. Compute it with
    ``regulog_server.middleware.auth.hash_api_key(key)`` or
    ``printf %s "$KEY" | sha256sum``.
    """

    model_config = ConfigDict(extra="forbid")

    client_id: str
    key_sha256: str
    scopes: List[str] = Field(default_factory=list)

    @field_validator("client_id")
    @classmethod
    def _check_client_id(cls, value: str) -> str:
        if not _CLIENT_ID_RE.match(value):
            raise ValueError(
                "client_id must be 1-128 characters of letters, digits and . _ : @ -"
            )
        return value

    @field_validator("key_sha256")
    @classmethod
    def _check_hash(cls, value: str) -> str:
        value = value.replace(":", "").strip().lower()
        if not _SHA256_RE.match(value):
            raise ValueError("key_sha256 must be a 64-character SHA-256 hex digest")
        return value

    @field_validator("scopes")
    @classmethod
    def _check_scopes(cls, value: List[str]) -> List[str]:
        unknown = sorted(set(value) - API_KEY_SCOPES)
        if unknown:
            raise ValueError(
                f"unknown scope(s) {unknown}; expected some of {sorted(API_KEY_SCOPES)}"
            )
        return value


class ServerSettings(BaseSettings):
    """Process-level configuration loaded from environment + ``.env``."""

    model_config = SettingsConfigDict(
        env_prefix="REGULOG_SERVER_",
        env_file=".env",
        env_file_encoding="utf-8",
        extra="ignore",
        case_sensitive=False,
    )

    # --- bind / network --------------------------------------------------
    bind_host: str = "0.0.0.0"
    bind_port: int = 8080

    # --- logging ---------------------------------------------------------
    log_level: str = "INFO"
    log_format: str = "json"  # "json" | "text"

    # --- proof persistence ----------------------------------------------
    proof_store: str = "fs:///tmp/regulog/proofs"  # fs:// | s3:// | postgres://
    persist_proofs: bool = True

    # --- request handling ------------------------------------------------
    batch_concurrency: int = 16

    # --- auth ------------------------------------------------------------
    auth_mode: str = "none"  # none | bearer | mtls | api_keys
    auth_token: Optional[str] = None
    # mtls mode trusts X-Client-Cert only from these proxy addresses (IPs or
    # CIDR ranges). Required when auth_mode=mtls: without it any client that
    # reaches the port could set the header itself (issue #6).
    mtls_trusted_proxies: List[str] = Field(default_factory=list)
    # Optional: a shared secret the proxy sends in X-Regulog-Proxy-Secret.
    mtls_proxy_secret: Optional[str] = None
    # Optional: SHA-256 fingerprints (hex, colons allowed) of the client
    # certificates to admit. The forwarded certificate must be PEM
    # (URL-encoded is fine, as nginx's $ssl_client_escaped_cert sends it).
    mtls_allowed_fingerprints: List[str] = Field(default_factory=list)
    # api_keys mode: per-client keys, hashed, with scopes (issue #46). Give
    # them inline (REGULOG_SERVER_API_KEYS as a JSON list) and/or in a JSON
    # file (REGULOG_SERVER_API_KEYS_FILE); the two lists are combined.
    api_keys: List[ApiKeyEntry] = Field(default_factory=list)
    api_keys_file: Optional[str] = None
    # Require credentials for /v1/metrics (in api_keys mode: the metrics:read
    # scope). Off by default so existing scrapers keep working. No effect
    # with auth_mode=none.
    protect_metrics: bool = False

    # --- readiness -------------------------------------------------------
    allow_empty_pack_set: bool = False

    # --- local web UI ----------------------------------------------------
    # Serves the UI at /ui and the sample-pack tour API at /v1/samples. Off by
    # default; `regulog ui` turns it on and binds to 127.0.0.1.
    ui_enabled: bool = False

    # --- CORS ------------------------------------------------------------
    cors_origins: List[str] = Field(default_factory=list)


__all__ = ["API_KEY_SCOPES", "ApiKeyEntry", "ServerSettings"]
