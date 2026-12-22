"""Proof retrieval + replay.

Replay is the operational hook regulators care about: a year after a verdict
was emitted, can we reproduce it byte-for-byte from the persisted record? The
endpoint reads the record, re-evaluates the kernel against the persisted
inputs, and reports two booleans:

* ``digests_match`` — does the freshly-computed rule-pack content hash equal
  the one written into the original record? (False means rule drift.)
* ``verdict_matches`` — does the freshly-computed compliant/violations tuple
  equal the original? (False means engine drift even with identical inputs.)

The replayed verdict is returned so callers can diff it against the persisted
verdict if either bool comes back false.
"""

from __future__ import annotations

from typing import Any, Dict, List

from fastapi import APIRouter, HTTPException, Request, status

from regulog_core import content_hash_rule_pack

from regulog_server.middleware.auth import (
    can_access_proof,
    current_principal,
    require_scope,
)
from regulog_server.middleware.metrics import PROOF_STORE_OPS
from regulog_server.models import (
    ClientProfileModel,
    ProofList,
    ProofResponse,
    RegulationModel,
    ReplayResponse,
    VerifyRequest,
)
from regulog_server.routes.verify import _verify_one


router = APIRouter(tags=["proofs"])

#: Upper bound on the records scanned when filtering the list by owner.
_LIST_SCAN_LIMIT = 500


def _not_found(proof_id: str) -> HTTPException:
    return HTTPException(
        status_code=status.HTTP_404_NOT_FOUND,
        detail=f"proof {proof_id!r} not found",
    )


def _proof_summary(record: Dict[str, Any]) -> Dict[str, Any]:
    inputs = record.get("inputs") or {}
    verdict = record.get("verdict") or {}
    kind = inputs.get("kind") or "verify"
    text = inputs.get("text") if kind != "verify" else inputs.get("scenario")
    return {
        "proof_id": record.get("proof_id"),
        "evaluated_at": record.get("evaluated_at"),
        "kind": kind,
        "rule_pack": (inputs.get("pack_id") or inputs.get("rules_pack")
                      or (f"carveout:{inputs['pack']}" if inputs.get("pack") else "inline")),
        "verdict": verdict.get("verdict") or (
            "released" if verdict.get("compliant") else "blocked"
        ),
        "compliant": verdict.get("compliant"),
        "regulations_cited": verdict.get("regulations_cited") or [],
        "text": (str(text or "")[:160]),
    }


@router.get(
    "/proofs",
    response_model=ProofList,
    summary="List the most recent stored proof records",
    dependencies=[require_scope("proofs:read")],
)
async def list_proofs(request: Request, limit: int = 50) -> ProofList:
    limit = max(1, min(limit, 500))
    principal = current_principal(request)
    if principal is None or principal.is_admin:
        records = await request.app.state.proof_store.list(limit=limit)
    else:
        # api_keys mode: only the caller's own proofs. Scan a bounded window
        # of recent records, then filter, so other clients' records never
        # leave the server.
        scanned = await request.app.state.proof_store.list(limit=_LIST_SCAN_LIMIT)
        records = [r for r in scanned if can_access_proof(request, r)][:limit]
    PROOF_STORE_OPS.labels(op="list", outcome="success").inc()
    return ProofList(proofs=[_proof_summary(r) for r in records])


@router.get(
    "/proofs/{proof_id}",
    response_model=ProofResponse,
    summary="Fetch a stored proof record by id",
    dependencies=[require_scope("proofs:read")],
)
async def get_proof(proof_id: str, request: Request) -> ProofResponse:
    proof_store = request.app.state.proof_store
    try:
        record = await proof_store.get(proof_id)
    except ValueError as exc:
        PROOF_STORE_OPS.labels(op="get", outcome="error").inc()
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    if record is None:
        PROOF_STORE_OPS.labels(op="get", outcome="miss").inc()
        raise _not_found(proof_id)
    if not can_access_proof(request, record):
        # Same answer as a missing proof, so ids of other clients' proofs
        # cannot be probed.
        PROOF_STORE_OPS.labels(op="get", outcome="miss").inc()
        raise _not_found(proof_id)
    PROOF_STORE_OPS.labels(op="get", outcome="success").inc()
    return ProofResponse(proof_id=proof_id, record=record)


def _reconstruct_verify_request(record: Dict[str, Any]) -> VerifyRequest:
    inputs = record.get("inputs") or {}
    profile_data: Dict[str, Any] = inputs.get("client_profile") or {}
    regs_data: List[Dict[str, Any]] = inputs.get("rules") or []

    return VerifyRequest(
        scenario=str(inputs.get("scenario") or ""),
        client_profile=ClientProfileModel(**profile_data),
        rules_pack=inputs.get("rules_pack"),
        rules=[RegulationModel(**reg) for reg in regs_data] if regs_data else None,
        domain=str(inputs.get("domain") or "financial_services"),
        top_k=int(inputs.get("top_k") or 5),
        persist=False,  # replay is read-only
    )


def _verdict_equal(persisted: Dict[str, Any], recomputed: Dict[str, Any]) -> bool:
    """Compare the parts of a verdict that should be deterministic.

    We deliberately ignore ``proof_id`` (timestamp + uuid), the
    ``verification_time_ms`` (wall-clock varies), and any field added in a
    later version that wasn't in the persisted record.
    """
    keys = ("verdict", "compliant", "violations", "regulations_cited")
    for k in keys:
        if k in persisted and persisted.get(k) != recomputed.get(k):
            return False
    return True


@router.post(
    "/proofs/{proof_id}/replay",
    response_model=ReplayResponse,
    summary="Re-evaluate a stored proof and compare verdicts",
    dependencies=[require_scope("proofs:replay")],
)
async def replay_proof(proof_id: str, request: Request) -> ReplayResponse:
    state = request.app.state
    try:
        record = await state.proof_store.get(proof_id)
    except ValueError as exc:
        PROOF_STORE_OPS.labels(op="replay", outcome="error").inc()
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    if record is None:
        PROOF_STORE_OPS.labels(op="replay", outcome="miss").inc()
        raise _not_found(proof_id)
    if not can_access_proof(request, record):
        PROOF_STORE_OPS.labels(op="replay", outcome="miss").inc()
        raise _not_found(proof_id)

    if (record.get("inputs") or {}).get("kind") == "regulog.carveout/v1":
        return await _replay_carveout(record)

    persisted_verdict = record.get("verdict") or {}
    persisted_digests = record.get("rule_pack_digests") or {}
    try:
        body = _reconstruct_verify_request(record)
    except ValueError as exc:  # pydantic.ValidationError is a ValueError
        PROOF_STORE_OPS.labels(op="replay", outcome="error").inc()
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail="stored proof has no rules to replay against",
        ) from exc

    response, _ = await _verify_one(
        body,
        verifier=state.verifier,
        rule_packs=state.rule_packs,
        proof_store=state.proof_store,
        settings=state.settings,
    )

    # Recompute the rule-pack digest with whatever the kernel was given.
    inputs = record.get("inputs") or {}
    regs_now: List[Dict[str, Any]] = inputs.get("rules") or []
    digest_key = body.rules_pack or "inline"
    new_digest = content_hash_rule_pack(regulations=regs_now, rules=None)
    digests_match = persisted_digests.get(digest_key) == new_digest

    verdict_matches = _verdict_equal(persisted_verdict, response.model_dump())
    PROOF_STORE_OPS.labels(op="replay", outcome="success").inc()

    return ReplayResponse(
        digests_match=digests_match,
        verdict_matches=verdict_matches,
        recomputed=response,
    )


async def _replay_carveout(record: Dict[str, Any]) -> ReplayResponse:
    """Re-run carveout on a carveout-backed proof; it must give the same decision_id."""
    import asyncio

    from regulog_server.routes.verify import _result_to_response

    try:
        from regulog_carveout import CarveoutUnavailable, replay
    except ImportError:
        raise HTTPException(status.HTTP_503_SERVICE_UNAVAILABLE,
                            detail="this proof was made with a carveout pack; install the "
                                   "carveout backend (regulog[carveout])") from None
    try:
        report = await asyncio.to_thread(replay, record)
    except CarveoutUnavailable as exc:
        raise HTTPException(status.HTTP_503_SERVICE_UNAVAILABLE, detail=str(exc)) from None
    except (KeyError, ValueError, TypeError) as exc:
        PROOF_STORE_OPS.labels(op="replay", outcome="error").inc()
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_ENTITY,
                            detail=f"cannot replay: {exc}") from None
    PROOF_STORE_OPS.labels(op="replay", outcome="success").inc()
    return ReplayResponse(
        digests_match=report["digests_match"],
        verdict_matches=report["reproduced"],
        decision_id_matches=report["decision_id_matches"],
        recomputed=_result_to_response(report["result"],
                                       fallback_proof_id=str(record.get("proof_id"))),
    )


__all__ = ["router"]
