"""The capability tour API behind the local web UI (``regulog ui``).

Mounted only when ``settings.ui_enabled`` is true. Everything runs offline
against the illustrative sample packs in :mod:`regulog_core.samples`; nothing
here reads a filesystem path supplied by the client, and errors never include
server paths or tracebacks.

* ``GET  /v1/samples``                       packs, scenarios, adapters, disclaimer
* ``GET  /v1/samples/packs/{pack_id}``       a pack with its rules and Datalog
* ``POST /v1/samples/verify``                verify a scenario or your own text
* ``POST /v1/samples/retrieve``              which rules retrieval returns, and why
* ``POST /v1/samples/proofs/{id}/replay``    replay a stored sample-pack proof
* ``POST /v1/samples/adapter-run``           a LangGraph agent whose tool call is gated
* ``POST /v1/samples/ingest``                regulation text to candidate rules
* ``POST /v1/samples/carveout-run``          an adviser's tool call checked by carveout
"""

from __future__ import annotations

import asyncio
import logging
from typing import Any, Callable, Dict, List, Literal, Optional

from fastapi import APIRouter, HTTPException, Request, status
from pydantic import BaseModel, ConfigDict, Field

from regulog_core import samples
from regulog_core.samples import tour

from regulog_server.middleware.auth import (
    can_access_proof,
    proof_owner,
    require_scope,
    stamp_owner,
)
from regulog_server.middleware.metrics import PROOF_STORE_OPS
from regulog_server.models import ClientProfileModel

router = APIRouter(prefix="/samples", tags=["samples (local UI)"])

_log = logging.getLogger(__name__)


class SampleVerifyRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    scenario_id: Optional[str] = Field(
        default=None, description="A ready-made scenario; text and profile default to it.",
    )
    pack_id: Optional[str] = None
    text: Optional[str] = Field(default=None, max_length=10_000)
    client_profile: Optional[ClientProfileModel] = None
    stale_audit: Optional[bool] = None
    retrieval: Optional[Literal["all", "top_k"]] = None
    top_k: int = Field(default=5, ge=1, le=20)
    persist: bool = True


class RetrieveRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    pack_id: str = "fca-conduct"
    query: str = Field(..., min_length=1, max_length=2_000)
    top_k: int = Field(default=5, ge=1, le=20)


class IngestRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    text: Optional[str] = Field(default=None, max_length=tour.MAX_INGEST_CHARS)
    mode: Literal["offline", "llm"] = "offline"


class CarveoutRunRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    text: Optional[str] = Field(
        default=None, max_length=10_000,
        description="Replace the drafted promotion; the client and deployment facts stay.",
    )
    require_approved: bool = Field(
        default=False,
        description="carveout's default is true: every draft rule then escalates.",
    )
    persist: bool = True


async def _persist(request: Request, record: Dict[str, Any], persist: bool) -> bool:
    if not (persist and request.app.state.settings.persist_proofs):
        return False
    try:
        await request.app.state.proof_store.put(stamp_owner(record, proof_owner(request)))
        PROOF_STORE_OPS.labels(op="put", outcome="success").inc()
        return True
    except Exception:
        PROOF_STORE_OPS.labels(op="put", outcome="error").inc()
        _log.exception("could not persist sample proof record")
        return False


async def _call(fn: Callable[..., Any], *args: Any, **kwargs: Any) -> Any:
    """Run a sample/tour function off the event loop with clean errors."""
    try:
        return await asyncio.to_thread(fn, *args, **kwargs)
    except tour.MissingCapability as exc:
        raise HTTPException(status.HTTP_503_SERVICE_UNAVAILABLE,
                            detail=f"{exc.package} is not installed: {exc.hint}") from None
    except KeyError as exc:
        raise HTTPException(status.HTTP_404_NOT_FOUND, detail=str(exc.args[0])) from None
    except ValueError as exc:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_ENTITY, detail=str(exc)) from None
    except Exception:
        _log.exception("sample tour step failed")
        raise HTTPException(status.HTTP_500_INTERNAL_SERVER_ERROR,
                            detail="internal error (see the server log)") from None


_READ = [require_scope("rule-packs:read")]
_VERIFY = [require_scope("verify")]


@router.get("", summary="Sample packs, scenarios and adapter snippets for the UI",
            dependencies=_READ)
async def index() -> Dict[str, Any]:
    return {
        "disclaimer": samples.DISCLAIMER,
        "packs": [samples.pack_summary(p) for p in samples.list_packs()],
        "scenarios": [s.to_dict() for s in samples.list_scenarios()],
        "adapters": tour.ADAPTER_SNIPPETS,
        "llm_available": tour.llm_available(),
        "carveout_available": tour.carveout_available(),
    }


@router.get("/packs/{pack_id}", summary="A sample pack with its rules and Datalog",
            dependencies=_READ)
async def pack_detail(pack_id: str) -> Dict[str, Any]:
    pack = await _call(samples.get_pack, pack_id)
    return samples.pack_summary(pack, with_rules=True)


@router.post("/verify", summary="Verify a ready-made scenario or your own text",
             dependencies=_VERIFY)
async def verify(body: SampleVerifyRequest, request: Request) -> Dict[str, Any]:
    sc = None
    if body.scenario_id:
        sc = await _call(samples.get_scenario, body.scenario_id)
    pack_id = body.pack_id or (sc.pack_id if sc else None)
    if not pack_id:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_ENTITY,
                            detail="give scenario_id or pack_id")
    text = body.text if body.text is not None else (sc.text if sc else "")
    if not text.strip():
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_ENTITY, detail="text is empty")
    profile = (body.client_profile.model_dump() if body.client_profile
               else (sc.client_profile if sc else {}))
    out = await _call(
        tour.run_request,
        pack_id,
        text,
        profile,
        stale_audit=body.stale_audit if body.stale_audit is not None
        else bool(sc and sc.stale_audit),
        retrieval=body.retrieval or (sc.retrieval if sc else "all"),
        top_k=body.top_k,
        scenario=sc,
    )
    record = out.pop("record")
    out["persisted"] = await _persist(request, record, body.persist)
    out["rule_pack_digests"] = record["rule_pack_digests"]
    return out


@router.post("/retrieve", summary="Which rules retrieval returns for a query, and why",
             dependencies=_READ)
async def retrieve(body: RetrieveRequest) -> Dict[str, Any]:
    return await _call(tour.retrieve, body.pack_id, body.query, body.top_k)


@router.post("/proofs/{proof_id}/replay", summary="Replay a stored sample-pack proof record",
             dependencies=[require_scope("proofs:replay")])
async def replay(proof_id: str, request: Request) -> Dict[str, Any]:
    try:
        record = await request.app.state.proof_store.get(proof_id)
    except ValueError:
        raise HTTPException(status.HTTP_400_BAD_REQUEST, detail="invalid proof id") from None
    if record is None or not can_access_proof(request, record):
        raise HTTPException(status.HTTP_404_NOT_FOUND, detail="proof not found")
    if (record.get("inputs") or {}).get("kind") != samples.RECORD_KIND:
        raise HTTPException(
            status.HTTP_409_CONFLICT,
            detail="not a sample-pack record; use POST /v1/proofs/{id}/replay",
        )
    return await _call(samples.replay, record)


@router.post("/adapter-run", summary="Run a LangGraph agent whose tool call regulog gates",
             dependencies=_VERIFY)
async def adapter_run() -> Dict[str, Any]:
    return await _call(tour.adapter_run)


@router.post("/carveout-run",
             summary="An AI adviser's send_promotion call checked against a carveout pack",
             dependencies=_VERIFY)
async def carveout_run(body: CarveoutRunRequest, request: Request) -> Dict[str, Any]:
    out = await _call(tour.carveout_run, body.text, require_approved=body.require_approved)
    record = out.pop("record")
    out["proof_id"] = record["proof_id"]
    out["persisted"] = await _persist(request, record, body.persist)
    return out


@router.post("/ingest", summary="Regulation text to candidate rules and Datalog skeletons",
             dependencies=_VERIFY)
async def ingest(body: IngestRequest) -> Dict[str, Any]:
    return await _call(tour.ingest, body.text, mode=body.mode)


__all__: List[str] = ["router"]
