"""``POST /v1/verify`` and ``POST /v1/verify:batch``.

The single hottest path in the regulog toolkit. Two design notes:

* The kernel call (``verifier.verify``) is already async, but the underlying
  :class:`regulog_core.PythonDatalogBackend` is CPU-bound forward-chaining. For
  small rule packs (the < 100-rule production target) it returns in a few
  hundred microseconds; if a deployment grows into the multi-thousand-rule
  range it should consider running the kernel on a thread pool.
* Batch requests are fanned out with :func:`asyncio.gather` bounded by a
  semaphore sized from ``settings.batch_concurrency``. This keeps fast
  requests from being head-of-line-blocked by a slow one and prevents
  unbounded fan-out from a hostile client.
"""

from __future__ import annotations

import asyncio
import time
from datetime import datetime, timezone
from typing import Any, Dict, List, Optional, Tuple

from fastapi import APIRouter, HTTPException, Request, status

from regulog_core import (
    ClientProfile,
    ComplianceVerifier,
    content_hash_rule_pack,
    make_proof_record,
)

from regulog_server.middleware.auth import proof_owner, require_scope, stamp_owner
from regulog_server.middleware.metrics import (
    PROOF_STORE_OPS,
    VERIFY_DURATION,
    VERIFY_REQUESTS,
)
from regulog_server.models import (
    BatchVerifyRequest,
    BatchVerifyResponse,
    ClientProfileModel,
    RegulationModel,
    VerifyRequest,
    VerifyResponse,
)
from regulog_server.settings import ServerSettings


router = APIRouter(tags=["verify"])


def _to_client_profile(model: ClientProfileModel) -> ClientProfile:
    return ClientProfile(
        knowledge_score=model.knowledge_score,
        liquid_assets=model.liquid_assets,
        age=model.age,
        risk_tolerance=model.risk_tolerance,
        is_retail=model.is_retail,
    )


def _resolve_regulations(
    body: VerifyRequest, rule_packs: Dict[str, Any]
) -> List[Dict[str, Any]]:
    """Return the regulation list to evaluate against (see :func:`_resolve_pack`)."""
    return _resolve_pack(body, rule_packs)[0]


def _load_pack(name: str, rule_packs: Dict[str, Any]) -> Any:
    """Materialise an installed pack, or a backend pack (``carveout:<pack-id>``).

    Not installed -> 503 (the server is not configured for it), with an install
    hint for a known backend.
    """
    from regulog_core import RulePackUnavailable
    from regulog_core._registry import get_backend_rule_pack

    if name in rule_packs:
        try:
            return rule_packs[name]()  # invoke factory lazily
        except Exception as exc:  # pragma: no cover - factory user code
            raise HTTPException(
                status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
                detail=f"failed to load rule pack {name!r}: {exc}",
            ) from exc
    try:
        pack = get_backend_rule_pack(name)
    except RulePackUnavailable as exc:
        raise HTTPException(status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
                            detail=str(exc)) from None
    except KeyError as exc:
        raise HTTPException(status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
                            detail=str(exc.args[0] if exc.args else exc)) from None
    if pack is None:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail=(
                f"rule pack {name!r} is not installed; "
                f"available: {sorted(rule_packs) or '(none)'}"
            ),
        )
    return pack


def _resolve_pack(
    body: VerifyRequest, rule_packs: Dict[str, Any]
) -> Tuple[List[Dict[str, Any]], Optional[Dict[str, Any]]]:
    """Return ``(regulations, backend pack or None)``.

    Inline ``rules`` always wins. If only ``rules_pack`` is given, look the
    pack up via the entry-point registry already discovered at boot, or via a
    backend (``carveout:<pack-id>``). A backend pack (one with a
    ``verifier_factory``) brings its own verifier.
    """
    if body.rules:
        return [reg.model_dump() for reg in body.rules], None
    if body.rules_pack:
        pack = _load_pack(body.rules_pack, rule_packs)
        backend = pack if isinstance(pack, dict) and pack.get("verifier_factory") else None
        return _extract_regulations_from_pack(pack), backend
    return [], None


def _extract_regulations_from_pack(pack: Any) -> List[Dict[str, Any]]:
    """Pull ``[{id, text, ...}]`` out of an entry-point-loaded pack object.

    The pack contract is intentionally loose: a dict with a ``regulations``
    key, a dataclass exposing ``regulations``, or any iterable of regulation
    dicts. We accept all three.
    """
    regs: Any = None
    if isinstance(pack, dict):
        regs = pack.get("regulations")
    else:
        regs = getattr(pack, "regulations", None)

    if regs is None:
        return []

    out: List[Dict[str, Any]] = []
    for reg in regs:
        if isinstance(reg, dict):
            out.append(reg)
        elif hasattr(reg, "id") and hasattr(reg, "text"):
            out.append({"id": reg.id, "text": reg.text})
    return out


def _result_to_response(result: Any, *, fallback_proof_id: str) -> VerifyResponse:
    return VerifyResponse(
        proof_id=result.proof_id or fallback_proof_id,
        verdict=result.verdict,
        compliant=bool(result.compliant),
        violations=list(result.violations or []),
        regulations_cited=list(result.regulations_cited or []),
        regulations_considered=list(result.regulations_considered or []),
        regulations_retrieved=list(result.regulations_retrieved or []),
        escalation_required=bool(result.escalation_required),
        escalation_reasons=list(result.escalation_reasons or []),
        derivation_steps=list(result.derivation_steps or []),
        engines_run=list(result.engines_run or []),
        engines_consistent=result.engines_consistent,
        verification_time_ms=int(result.verification_time_ms or 0),
        profile_defaults=list(getattr(result, "profile_defaults", None) or []),
        carveout=getattr(result, "carveout", None) or None,
    )


def _build_proof_record(
    *,
    body: VerifyRequest,
    regulations: List[Dict[str, Any]],
    response: VerifyResponse,
) -> Dict[str, Any]:
    digest = content_hash_rule_pack(regulations=regulations, rules=None)
    digest_key = body.rules_pack or "inline"
    record = make_proof_record(
        inputs={
            "scenario": body.scenario,
            "client_profile": body.client_profile.model_dump(),
            "rules_pack": body.rules_pack,
            "rules": regulations,
            "domain": body.domain,
            "top_k": body.top_k,
        },
        verdict=response.model_dump(),
        rule_pack_digests={digest_key: digest},
        proof_id=response.proof_id,
    )
    return record


async def _verify_one(
    body: VerifyRequest,
    *,
    verifier: ComplianceVerifier,
    rule_packs: Dict[str, Any],
    proof_store: Any,
    settings: ServerSettings,
    owner: Optional[str] = None,
) -> Tuple[VerifyResponse, Dict[str, Any] | None]:
    regulations, backend = _resolve_pack(body, rule_packs)
    if backend is None and (body.facts is not None or not body.require_approved):
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail="'facts' and 'require_approved' need a fact-based rule pack such as "
                   "'carveout:<pack-id>'",
        )
    profile = _to_client_profile(body.client_profile)

    start = time.perf_counter()
    fallback_proof_id = (
        f"REGULOG-{datetime.now(timezone.utc).strftime('%Y%m%d-%H%M%S')}-pending"
    )
    try:
        if backend is not None:
            kernel = backend["verifier_factory"](require_approved=body.require_approved)
            result = await kernel.verify(
                scenario=body.scenario,
                client_profile=profile,
                domain=body.domain,
                top_k=body.top_k,
                facts=body.facts,
            )
        else:
            result = await verifier.verify(
                scenario=body.scenario,
                client_profile=profile,
                domain=body.domain,
                top_k=body.top_k,
                regulations=regulations,
            )
    except Exception:
        VERIFY_REQUESTS.labels(outcome="error").inc()
        raise
    finally:
        VERIFY_DURATION.observe(time.perf_counter() - start)

    response = _result_to_response(result, fallback_proof_id=fallback_proof_id)
    VERIFY_REQUESTS.labels(
        outcome="compliant" if response.compliant else "noncompliant",
    ).inc()

    # Decide persistence
    persist = body.persist if body.persist is not None else settings.persist_proofs
    record: Dict[str, Any] | None = None
    if persist:
        if backend is not None and backend.get("make_record"):
            record = backend["make_record"](result)
            record["inputs"]["rules_pack"] = body.rules_pack
        else:
            record = _build_proof_record(
                body=body, regulations=regulations, response=response,
            )
        stamp_owner(record, owner)
        try:
            await proof_store.put(record)
            PROOF_STORE_OPS.labels(op="put", outcome="success").inc()
        except Exception:
            PROOF_STORE_OPS.labels(op="put", outcome="error").inc()
            raise

    return response, record


@router.post(
    "/verify",
    response_model=VerifyResponse,
    summary="Verify a single scenario against a rule pack or inline rules",
    dependencies=[require_scope("verify")],
)
async def verify(body: VerifyRequest, request: Request) -> VerifyResponse:
    state = request.app.state
    response, _ = await _verify_one(
        body,
        verifier=state.verifier,
        rule_packs=state.rule_packs,
        proof_store=state.proof_store,
        settings=state.settings,
        owner=proof_owner(request),
    )
    return response


@router.post(
    "/verify:batch",
    response_model=BatchVerifyResponse,
    summary="Verify a list of scenarios concurrently",
    dependencies=[require_scope("verify")],
)
async def verify_batch(
    body: BatchVerifyRequest, request: Request,
) -> BatchVerifyResponse:
    state = request.app.state
    semaphore = asyncio.Semaphore(state.settings.batch_concurrency)
    owner = proof_owner(request)

    async def _bounded(req: VerifyRequest) -> VerifyResponse:
        async with semaphore:
            response, _ = await _verify_one(
                req,
                verifier=state.verifier,
                rule_packs=state.rule_packs,
                proof_store=state.proof_store,
                settings=state.settings,
                owner=owner,
            )
            return response

    results = await asyncio.gather(*(_bounded(r) for r in body.requests))
    return BatchVerifyResponse(results=list(results))


# Re-exported helpers for the proofs route (replay needs them)
__all__ = [
    "router",
    "_resolve_regulations",
    "_resolve_pack",
    "_load_pack",
    "_to_client_profile",
    "_result_to_response",
    "_extract_regulations_from_pack",
    "_verify_one",
    "RegulationModel",
]
