"""Rule-pack discovery + introspection endpoints.

Backed by :func:`regulog_core.discover_rule_packs` (entry-point group
``regulog.rule_packs``). The list endpoint never invokes a factory — it only
inspects entry-point names and tries to read a cached version. The detail
endpoint *does* invoke the factory, which in turn pulls in whatever the
domain pack chose to import.
"""

from __future__ import annotations

from typing import Any, Dict, List

from fastapi import APIRouter, HTTPException, Request, status

from regulog_server.middleware.auth import require_scope
from regulog_server.models import (
    RulePackDetail,
    RulePackSummary,
    RulePacksList,
)
from regulog_server.routes.verify import _extract_regulations_from_pack, _load_pack


router = APIRouter(tags=["rule-packs"], dependencies=[require_scope("rule-packs:read")])


def _summarise(pack_id: str, factory: Any) -> RulePackSummary:
    """Cheap summary that does NOT invoke the factory (which can be expensive).

    We can only tell the rule count by loading the pack, so until a richer
    entry-point metadata convention exists we report ``rules_count=0`` and a
    version of ``"unknown"``. The detail endpoint provides the real numbers.
    """
    return RulePackSummary(id=pack_id, version="unknown", rules_count=0)


_JSON_SAFE_METADATA_KEYS = (
    "id", "version", "title", "description", "jurisdictions",
    "jurisdiction", "authority", "issuer", "rules_count", "digests",
    "backend", "caveat", "facts",
)


def _detailed_summary(pack_id: str, pack: Any) -> RulePackDetail:
    """Dehydrate a pack dict to JSON-safe metadata.

    The pack factory may include non-serialisable values (verifier class,
    scenarios callable, etc.). We only surface the known-safe metadata keys.
    """
    metadata: Dict[str, Any] = {}
    if isinstance(pack, dict):
        for key in _JSON_SAFE_METADATA_KEYS:
            if key in pack:
                metadata[key] = pack[key]
    else:
        for key in _JSON_SAFE_METADATA_KEYS:
            v = getattr(pack, key, None)
            if v is not None:
                metadata[key] = v

    version = metadata.get("version") or getattr(pack, "version", "unknown")
    regulations = _extract_regulations_from_pack(pack)
    total = len(regulations)
    truncated: List[Dict[str, Any]] = regulations[:50]
    return RulePackDetail(
        id=pack_id,
        version=str(version),
        rules_count=total,
        total=total,
        rules=truncated,
        metadata=metadata,
    )


@router.get(
    "/rule-packs",
    response_model=RulePacksList,
    summary="List installed rule packs",
)
async def list_rule_packs(request: Request) -> RulePacksList:
    rule_packs: Dict[str, Any] = request.app.state.rule_packs
    packs = [_summarise(pid, factory) for pid, factory in sorted(rule_packs.items())]
    packs += [RulePackSummary(id=pid) for pid in _backend_pack_ids()]
    return RulePacksList(packs=packs)


def _backend_pack_ids() -> List[str]:
    """Packs a backend can serve (``carveout:<id>``), if the backend lists them."""
    from regulog_core import discover_rule_pack_backends

    out: List[str] = []
    try:
        backends = discover_rule_pack_backends()
    except Exception:  # pragma: no cover - a broken backend must not break the list
        return out
    for factory in backends.values():
        lister = getattr(factory, "list_pack_ids", None)
        if callable(lister):
            try:
                out.extend(lister())
            except Exception:  # pragma: no cover
                continue
    return sorted(out)


@router.get(
    "/rule-packs/{pack_id:path}",
    response_model=RulePackDetail,
    summary="Inspect a rule pack: metadata + first 50 regulations",
)
async def get_rule_pack(pack_id: str, request: Request) -> RulePackDetail:
    rule_packs: Dict[str, Any] = request.app.state.rule_packs
    if pack_id not in rule_packs:
        from regulog_core._registry import split_pack_ref

        if split_pack_ref(pack_id)[0] is not None:
            return _detailed_summary(pack_id, _load_pack(pack_id, rule_packs))
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=(
                f"rule pack {pack_id!r} is not installed; "
                f"available: {sorted(rule_packs) or '(none)'}"
            ),
        )
    try:
        pack = rule_packs[pack_id]()
    except Exception as exc:  # pragma: no cover - factory user code
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail=f"failed to load rule pack {pack_id!r}: {exc}",
        ) from exc
    return _detailed_summary(pack_id, pack)


__all__ = ["router"]
