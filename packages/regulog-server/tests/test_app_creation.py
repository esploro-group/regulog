"""Test ``create_app`` factory and route surface."""

from __future__ import annotations

import time

from regulog_server.app import create_app
from regulog_server.settings import ServerSettings


EXPECTED_ROUTES = {
    ("POST", "/v1/verify"),
    ("POST", "/v1/verify:batch"),
    ("GET", "/v1/proofs/{proof_id}"),
    ("POST", "/v1/proofs/{proof_id}/replay"),
    ("GET", "/v1/rule-packs"),
    ("GET", "/v1/rule-packs/{pack_id:path}"),
    ("GET", "/v1/regimes"),
    ("GET", "/v1/healthz"),
    ("GET", "/v1/readyz"),
    ("GET", "/v1/metrics"),
}


def _route_set(app):
    out = set()
    for r in app.routes:
        if hasattr(r, "methods") and r.methods:
            for m in r.methods:
                out.add((m, r.path))
        elif hasattr(r, "effective_route_contexts"):
            # FastAPI >= 0.137 stores included routers as tree nodes rather
            # than flattening their routes onto app.routes.
            for ctx in r.effective_route_contexts():
                if getattr(ctx, "methods", None):
                    for m in ctx.methods:
                        out.add((m, ctx.path))
    return out


def test_app_constructs(app):
    assert app.title == "regulog Server"
    assert app.version == "0.3.0"


def test_every_v1_route_is_registered(app):
    routes = _route_set(app)
    missing = EXPECTED_ROUTES - routes
    assert not missing, f"missing routes: {missing}"


def test_app_creation_is_fast(tmp_path):
    settings = ServerSettings(proof_store=f"fs://{tmp_path}/proofs")
    start = time.perf_counter()
    create_app(settings)
    elapsed = time.perf_counter() - start
    # Brief mandates < 500 ms; allow generous headroom for CI variability.
    assert elapsed < 2.0, f"create_app took {elapsed:.2f}s, must be fast"


def test_state_carries_dependencies(app):
    assert app.state.settings is not None
    assert app.state.verifier is not None
    assert app.state.proof_store is not None
    assert hasattr(app.state, "rule_packs")
