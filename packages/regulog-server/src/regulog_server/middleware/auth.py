"""Authentication middleware.

Three modes:

* ``none`` — every request is admitted. The default for development.
* ``bearer`` — the request must carry ``Authorization: Bearer <token>`` whose
  token equals ``settings.auth_token``. ``settings.auth_token`` must be set
  or the server refuses to start.
* ``mtls`` — TLS with client certificates terminates at a reverse proxy,
  which forwards the verified certificate in ``X-Client-Cert``. Trust model:

  - the header is only believed when the TCP peer is one of
    ``settings.mtls_trusted_proxies`` (IPs or CIDRs). This list is required;
    with it empty every request is refused (500, misconfigured), because
    otherwise any client that can reach the port could set the header;
  - if ``settings.mtls_proxy_secret`` is set, the proxy must also send it in
    ``X-Regulog-Proxy-Secret``;
  - if ``settings.mtls_allowed_fingerprints`` is set, the SHA-256 fingerprint
    of the forwarded PEM certificate must be in it.

  Certificate chain validation remains the proxy's job. Never expose the
  server port directly: bind it to an address only the proxy can reach.

* ``api_keys`` — several clients, each with its own key, sent as
  ``Authorization: Bearer <key>``. The server holds only the SHA-256 digest of
  each key (``settings.api_keys`` and/or ``settings.api_keys_file``), together
  with a client id and scopes. The presented key is hashed and compared with
  every configured digest using :func:`hmac.compare_digest`, without an early
  exit, so timing does not reveal which digest came close. A missing or
  unknown key is 401; a known key without the route's scope is 403 (enforced
  per route by :func:`require_scope`). Proofs are stamped with the creating
  client's id and only that client (or an ``admin`` key) can read or replay
  them; see :func:`can_access_proof`.

Health endpoints (``/v1/healthz``, ``/v1/readyz``) are always accessible
regardless of mode so liveness probes keep working. ``/v1/metrics`` is too,
unless ``settings.protect_metrics`` is on.
"""

from __future__ import annotations

import base64
import hashlib
import hmac
import ipaddress
import json
import re
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Callable, Dict, Iterable, List, Optional
from urllib.parse import unquote

from fastapi import Depends, HTTPException, status
from starlette.middleware.base import BaseHTTPMiddleware
from starlette.requests import Request
from starlette.responses import JSONResponse, Response

from regulog_server.settings import ApiKeyEntry, ServerSettings


_PUBLIC_PATHS: frozenset[str] = frozenset({
    "/v1/healthz",
    "/v1/readyz",
    "/v1/metrics",
    "/openapi.json",
    "/docs",
    "/docs/oauth2-redirect",
    "/redoc",
})


_METRICS_PATH = "/v1/metrics"

#: Top-level field stamped on proof records persisted in api_keys mode.
OWNER_FIELD = "owner_client_id"


def _is_public(path: str, public: Iterable[str] = _PUBLIC_PATHS) -> bool:
    if path in public:
        return True
    # FastAPI mounts /docs assets under /docs/...
    return path.startswith("/docs/") or path.startswith("/redoc/")


def _peer_is_trusted(host: Optional[str], trusted: List[str]) -> bool:
    if not host:
        return False
    try:
        addr = ipaddress.ip_address(host)
    except ValueError:
        return False
    for entry in trusted:
        try:
            if addr in ipaddress.ip_network(entry.strip(), strict=False):
                return True
        except ValueError:
            continue
    return False


_PEM_RE = re.compile(
    r"-----BEGIN CERTIFICATE-----(.+?)-----END CERTIFICATE-----", re.DOTALL,
)


def cert_fingerprint(header_value: str) -> Optional[str]:
    """SHA-256 fingerprint (lower-case hex) of a forwarded PEM certificate."""
    pem = unquote(header_value)
    match = _PEM_RE.search(pem)
    if not match:
        return None
    try:
        der = base64.b64decode("".join(match.group(1).split()), validate=True)
    except ValueError:
        return None
    return hashlib.sha256(der).hexdigest()


def _normalise_fp(fp: str) -> str:
    return fp.replace(":", "").strip().lower()


# ---------------------------------------------------------------------------
# api_keys mode
# ---------------------------------------------------------------------------


def hash_api_key(key: str) -> str:
    """SHA-256 hex digest of an API key: the value to configure as ``key_sha256``."""
    return hashlib.sha256(key.encode("utf-8")).hexdigest()


@dataclass(frozen=True)
class Principal:
    """The authenticated caller in ``auth_mode=api_keys``."""

    client_id: str
    scopes: frozenset[str]

    @property
    def is_admin(self) -> bool:
        return "admin" in self.scopes

    def has(self, scope: str) -> bool:
        return self.is_admin or scope in self.scopes


def load_api_keys(settings: ServerSettings) -> List[ApiKeyEntry]:
    """Combine ``settings.api_keys`` with the entries in ``settings.api_keys_file``.

    The file is JSON: either a list of entries or ``{"keys": [...]}``. Each
    entry is ``{"client_id": ..., "key_sha256": ..., "scopes": [...]}``.
    Raises :class:`ValueError` on an unreadable file, a malformed entry or a
    duplicate client id or digest, so a bad configuration fails at boot.
    """
    entries: List[ApiKeyEntry] = list(settings.api_keys)
    if settings.api_keys_file:
        path = Path(settings.api_keys_file)
        try:
            data: Any = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError) as exc:
            raise ValueError(f"cannot read api_keys_file {str(path)!r}: {exc}") from exc
        if isinstance(data, dict):
            data = data.get("keys")
        if not isinstance(data, list):
            raise ValueError(
                "api_keys_file must hold a JSON list of keys or {\"keys\": [...]}"
            )
        entries.extend(ApiKeyEntry.model_validate(item) for item in data)
    seen_ids: set[str] = set()
    seen_hashes: set[str] = set()
    for entry in entries:
        if entry.client_id in seen_ids:
            raise ValueError(f"duplicate api key client_id {entry.client_id!r}")
        if entry.key_sha256 in seen_hashes:
            raise ValueError(f"duplicate api key digest for client {entry.client_id!r}")
        seen_ids.add(entry.client_id)
        seen_hashes.add(entry.key_sha256)
    return entries


def _match_api_key(token: str, entries: List[ApiKeyEntry]) -> Optional[ApiKeyEntry]:
    presented = hash_api_key(token).encode("ascii")
    found: Optional[ApiKeyEntry] = None
    for entry in entries:
        # No early exit: every digest is compared on every request.
        if hmac.compare_digest(presented, entry.key_sha256.encode("ascii")):
            found = entry
    return found


def current_principal(request: Request) -> Optional[Principal]:
    """The api_keys caller, or ``None`` in every other mode (and on public paths)."""
    return getattr(request.state, "principal", None)


def require_scope(scope: str) -> Any:
    """A route dependency enforcing ``scope`` in ``auth_mode=api_keys``.

    In every other mode it admits the request, so the existing modes behave
    exactly as before.
    """

    def _check(request: Request) -> None:
        settings: ServerSettings = request.app.state.settings
        if (settings.auth_mode or "none").lower() != "api_keys":
            return
        principal = current_principal(request)
        if principal is None:
            if scope == "metrics:read" and not settings.protect_metrics:
                return
            raise HTTPException(status.HTTP_401_UNAUTHORIZED, detail="missing API key")
        if not principal.has(scope):
            raise HTTPException(
                status.HTTP_403_FORBIDDEN,
                detail=f"API key for client {principal.client_id!r} lacks scope {scope!r}",
            )

    return Depends(_check)


def proof_owner(request: Request) -> Optional[str]:
    """Client id to stamp on a proof persisted by this request (api_keys mode only)."""
    principal = current_principal(request)
    return principal.client_id if principal is not None else None


def stamp_owner(record: Dict[str, Any], owner: Optional[str]) -> Dict[str, Any]:
    if owner is not None:
        record[OWNER_FIELD] = owner
    return record


def can_access_proof(request: Request, record: Dict[str, Any]) -> bool:
    """Whether the caller may read or replay ``record``.

    Outside api_keys mode there is no caller identity, so every record is
    visible, as before. In api_keys mode a record is visible to the client
    that created it and to ``admin`` keys; records without an owner (made
    before the mode was turned on, or in another mode) are admin-only.
    """
    principal = current_principal(request)
    if principal is None:
        return True
    if principal.is_admin:
        return True
    owner = record.get(OWNER_FIELD)
    return isinstance(owner, str) and hmac.compare_digest(
        owner.encode("utf-8"), principal.client_id.encode("utf-8"),
    )


class AuthMiddleware(BaseHTTPMiddleware):
    """Bearer-token, mTLS and API-key gating per :class:`ServerSettings.auth_mode`."""

    def __init__(self, app, settings: ServerSettings) -> None:  # type: ignore[no-untyped-def]
        super().__init__(app)
        self.settings = settings
        mode = (settings.auth_mode or "none").lower()
        self._api_keys: List[ApiKeyEntry] = (
            load_api_keys(settings) if mode == "api_keys" else []
        )

    def _public(self, path: str) -> bool:
        if path == _METRICS_PATH and self.settings.protect_metrics:
            return False
        return _is_public(path)

    async def dispatch(self, request: Request, call_next) -> Response:  # type: ignore[no-untyped-def]
        mode = (self.settings.auth_mode or "none").lower()
        if mode == "none" or self._public(request.url.path):
            return await call_next(request)

        if mode == "api_keys":
            return await self._dispatch_api_keys(request, call_next)

        if mode == "bearer":
            expected = self.settings.auth_token
            if not expected:
                return JSONResponse(
                    {"detail": "server misconfigured: bearer auth requires auth_token"},
                    status_code=500,
                )
            header = request.headers.get("authorization", "")
            if not header.lower().startswith("bearer "):
                return JSONResponse(
                    {"detail": "missing bearer token"}, status_code=401,
                )
            token = header.split(" ", 1)[1].strip()
            if not hmac.compare_digest(
                token.encode("utf-8"), expected.encode("utf-8"),
            ):
                return JSONResponse(
                    {"detail": "invalid bearer token"}, status_code=401,
                )
            return await call_next(request)

        if mode == "mtls":
            settings = self.settings
            if not settings.mtls_trusted_proxies:
                return JSONResponse(
                    {"detail": "server misconfigured: mtls auth requires mtls_trusted_proxies"},
                    status_code=500,
                )
            peer = request.client.host if request.client else None
            if not _peer_is_trusted(peer, settings.mtls_trusted_proxies):
                return JSONResponse(
                    {"detail": "request did not come through a trusted proxy"},
                    status_code=401,
                )
            if settings.mtls_proxy_secret:
                sent = request.headers.get("x-regulog-proxy-secret", "")
                if not hmac.compare_digest(
                    sent.encode("utf-8"), settings.mtls_proxy_secret.encode("utf-8"),
                ):
                    return JSONResponse(
                        {"detail": "invalid proxy secret"}, status_code=401,
                    )
            cert = request.headers.get("x-client-cert", "").strip()
            if not cert:
                return JSONResponse(
                    {"detail": "missing X-Client-Cert from reverse proxy"},
                    status_code=401,
                )
            if settings.mtls_allowed_fingerprints:
                fp = cert_fingerprint(cert)
                allowed = {_normalise_fp(f) for f in settings.mtls_allowed_fingerprints}
                if fp is None or fp not in allowed:
                    return JSONResponse(
                        {"detail": "client certificate not allowed"}, status_code=401,
                    )
            return await call_next(request)

        return JSONResponse(
            {"detail": f"unknown auth_mode {mode!r}"}, status_code=500,
        )

    async def _dispatch_api_keys(
        self, request: Request, call_next: Callable[..., Any],
    ) -> Response:
        if not self._api_keys:
            return JSONResponse(
                {"detail": "server misconfigured: api_keys auth requires at least one key"},
                status_code=500,
            )
        header = request.headers.get("authorization", "")
        if not header.lower().startswith("bearer "):
            return JSONResponse(
                {"detail": "missing API key"}, status_code=401,
                headers={"WWW-Authenticate": "Bearer"},
            )
        entry = _match_api_key(header.split(" ", 1)[1].strip(), self._api_keys)
        if entry is None:
            return JSONResponse(
                {"detail": "invalid API key"}, status_code=401,
                headers={"WWW-Authenticate": "Bearer"},
            )
        request.state.principal = Principal(
            client_id=entry.client_id, scopes=frozenset(entry.scopes),
        )
        response: Response = await call_next(request)
        return response


__all__ = [
    "OWNER_FIELD",
    "AuthMiddleware",
    "Principal",
    "can_access_proof",
    "cert_fingerprint",
    "current_principal",
    "hash_api_key",
    "load_api_keys",
    "proof_owner",
    "require_scope",
    "stamp_owner",
]
