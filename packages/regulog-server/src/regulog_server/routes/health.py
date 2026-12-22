"""Liveness, readiness, and Prometheus metrics endpoints.

* ``/v1/healthz`` — process is alive. Always returns 200.
* ``/v1/readyz`` — the server is ready to serve traffic. Returns 200 only
  when (a) at least one rule pack is discoverable *or* the deployment
  explicitly opts into an empty pack set, *and* (b) the proof store is
  reachable. Returns 503 otherwise. Kubernetes uses this for the readiness
  probe — failing it removes the pod from the service load-balancer without
  killing it.
* ``/v1/metrics`` — Prometheus exposition. The histograms are populated by
  :mod:`regulog_server.middleware.metrics`.
"""

from __future__ import annotations

import asyncio

from fastapi import APIRouter, Request, Response
from fastapi.responses import JSONResponse

from regulog_server.middleware.auth import require_scope
from regulog_server.middleware.metrics import render_metrics
from regulog_server.models import HealthStatus


router = APIRouter(tags=["health"])


@router.get(
    "/healthz",
    response_model=HealthStatus,
    summary="Liveness probe — process is up",
)
async def healthz() -> HealthStatus:
    return HealthStatus(status="ok")


async def _proof_store_reachable(proof_store) -> bool:  # type: ignore[no-untyped-def]
    """Best-effort reachability check.

    For the filesystem store this is a directory existence check. For S3 /
    Postgres we issue a ``list(limit=1)`` and treat any exception as a
    failure. The check is timeboxed to avoid hanging the readiness probe.
    """
    try:
        await asyncio.wait_for(proof_store.list(limit=1), timeout=1.0)
        return True
    except Exception:
        return False


@router.get(
    "/readyz",
    summary="Readiness probe — packs loaded and proof store reachable",
)
async def readyz(request: Request) -> Response:
    state = request.app.state
    settings = state.settings
    rule_packs = state.rule_packs

    checks = {}
    pack_ok = bool(rule_packs) or settings.allow_empty_pack_set
    checks["rule_packs"] = "ok" if pack_ok else "no rule packs installed"

    store_ok = await _proof_store_reachable(state.proof_store)
    checks["proof_store"] = "ok" if store_ok else "unreachable"

    healthy = pack_ok and store_ok
    payload = HealthStatus(
        status="ok" if healthy else "degraded",
        checks=checks,
    ).model_dump()
    return JSONResponse(
        payload,
        status_code=200 if healthy else 503,
    )


@router.get(
    "/metrics",
    summary="Prometheus exposition",
    include_in_schema=False,
    dependencies=[require_scope("metrics:read")],
)
async def metrics() -> Response:
    return render_metrics()


__all__ = ["router"]
