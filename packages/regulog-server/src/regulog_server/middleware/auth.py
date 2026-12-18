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

Health and metrics endpoints (``/v1/healthz``, ``/v1/readyz``,
``/v1/metrics``) are always accessible regardless of mode so liveness probes
keep working.
"""

from __future__ import annotations

import base64
import hashlib
import hmac
import ipaddress
import re
from typing import Iterable, List, Optional
from urllib.parse import unquote

from starlette.middleware.base import BaseHTTPMiddleware
from starlette.requests import Request
from starlette.responses import JSONResponse, Response

from regulog_server.settings import ServerSettings


_PUBLIC_PATHS: frozenset[str] = frozenset({
    "/v1/healthz",
    "/v1/readyz",
    "/v1/metrics",
    "/openapi.json",
    "/docs",
    "/docs/oauth2-redirect",
    "/redoc",
})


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


class AuthMiddleware(BaseHTTPMiddleware):
    """Bearer-token + mTLS hook gating per :class:`ServerSettings.auth_mode`."""

    def __init__(self, app, settings: ServerSettings) -> None:  # type: ignore[no-untyped-def]
        super().__init__(app)
        self.settings = settings

    async def dispatch(self, request: Request, call_next) -> Response:  # type: ignore[no-untyped-def]
        mode = (self.settings.auth_mode or "none").lower()
        if mode == "none" or _is_public(request.url.path):
            return await call_next(request)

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


__all__ = ["AuthMiddleware", "cert_fingerprint"]
