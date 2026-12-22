"""FastAPI application factory.

A single function, :func:`create_app`, builds a fully wired regulog server. It
is deliberately cheap to call — the boot path must complete in well under
500 ms so deployers can use it as a smoke test in CI without paying for
embedding model loads or LLM client construction. In particular:

* ``ComplianceVerifier`` is constructed without a search tool by default; the
  retrieval-flavoured rule-pack lookup happens on demand inside the verify
  route, only when ``rules_pack`` is supplied.
* ``discover_rule_packs`` only inspects entry points — no factory is invoked
  at boot.
* The proof store is materialised eagerly so a misconfigured URL fails fast.

The factory is also the testing seam: pass a custom ``ServerSettings`` to
override the proof-store location, disable persistence, etc.
"""

from __future__ import annotations

import logging
from typing import Optional

from fastapi import FastAPI

import regulog_core

from regulog_server.middleware import install_middleware
from regulog_server.middleware.auth import load_api_keys
from regulog_server.routes import register_routes
from regulog_server.settings import ServerSettings
from regulog_server.storage.proofs import proof_store_from_url


__all__ = ["create_app"]


_log = logging.getLogger(__name__)


def create_app(settings: Optional[ServerSettings] = None) -> FastAPI:
    """Build a FastAPI app with every middleware and route wired."""
    settings = settings or ServerSettings()

    app = FastAPI(
        title="regulog Server",
        version="0.3.0",
        description=(
            "Production HTTP service for the regulog compliance toolkit. "
            "Wraps regulog-core's ComplianceVerifier with a JSON HTTP front-end, "
            "pluggable proof persistence, Prometheus metrics, and optional "
            "OpenTelemetry tracing."
        ),
        openapi_url="/openapi.json",
        docs_url="/docs",
        redoc_url="/redoc",
    )
    app.state.settings = settings

    # Lazy verifier: no search tool until a rule pack is referenced. Keeps the
    # boot path free of embedding model loads.
    app.state.verifier = regulog_core.ComplianceVerifier()

    # Materialise the proof store eagerly so a misconfigured URL fails at boot
    # rather than on first request.
    app.state.proof_store = proof_store_from_url(settings.proof_store)

    # Entry-point discovery only — does not invoke any factory yet.
    app.state.rule_packs = regulog_core.discover_rule_packs()

    # Starlette builds the middleware stack lazily, on the first request, so
    # validate the api_keys configuration here to fail at boot instead.
    if (settings.auth_mode or "none").lower() == "api_keys":
        load_api_keys(settings)

    install_middleware(app, settings)
    register_routes(app)

    _log.info(
        "regulog-server initialised",
        extra={
            "auth_mode": settings.auth_mode,
            "proof_store": settings.proof_store,
            "rule_packs": sorted(app.state.rule_packs),
        },
    )
    return app
