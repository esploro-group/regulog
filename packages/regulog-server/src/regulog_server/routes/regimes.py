"""``GET /v1/regimes``: the union of jurisdictions across installed packs.

Each rule pack carries its own notion of which jurisdiction(s) and
authorities its regulations cover. We surface that aggregated view so a
front-end UI can answer "which regimes does this server support?" without
having to load every pack and crawl its regulation list.

The metadata schema is intentionally lenient: any dict-shaped or attribute-
shaped pack with ``jurisdiction``, ``jurisdictions``, ``authority``, or
``authorities`` keys is accepted. Pack-by-pack details fall through to the
regulation level — if a regulation has its own ``jurisdiction``, we promote
it.
"""

from __future__ import annotations

from typing import Any, Dict, Iterable, List, Set

from fastapi import APIRouter, Request

from regulog_server.middleware.auth import require_scope
from regulog_server.models import RegimeSummary, RegimesList
from regulog_server.routes.verify import _extract_regulations_from_pack


router = APIRouter(tags=["regimes"], dependencies=[require_scope("rule-packs:read")])


def _as_list(value: Any) -> List[str]:
    if value is None:
        return []
    if isinstance(value, str):
        return [value]
    if isinstance(value, Iterable):
        return [str(v) for v in value if v]
    return []


def _collect_pack_regimes(pack_id: str, pack: Any) -> List[RegimeSummary]:
    """Build one or more :class:`RegimeSummary` rows from a loaded pack."""
    if isinstance(pack, dict):
        meta = pack
    else:
        meta = {
            k: getattr(pack, k, None)
            for k in (
                "jurisdiction",
                "jurisdictions",
                "authority",
                "authorities",
                "regulations",
            )
            if getattr(pack, k, None) is not None
        }

    pack_jurisdictions = _as_list(meta.get("jurisdiction")) + _as_list(
        meta.get("jurisdictions"),
    )
    pack_authorities = _as_list(meta.get("authority")) + _as_list(
        meta.get("authorities"),
    )

    regulations = _extract_regulations_from_pack(pack)
    by_jurisdiction: Dict[str, Set[str]] = {}
    counts: Dict[str, int] = {}
    for reg in regulations:
        j = reg.get("jurisdiction") or "unknown"
        counts[j] = counts.get(j, 0) + 1
        a = reg.get("authority")
        if a:
            by_jurisdiction.setdefault(j, set()).add(str(a))

    if not regulations and pack_jurisdictions:
        return [
            RegimeSummary(
                jurisdiction=j,
                pack_id=pack_id,
                rules_count=0,
                authorities=sorted(set(pack_authorities)),
            )
            for j in sorted(set(pack_jurisdictions))
        ]

    if not counts and not pack_jurisdictions:
        return []

    out: List[RegimeSummary] = []
    for j in sorted(counts):
        authorities = sorted(by_jurisdiction.get(j, set()) | set(pack_authorities))
        out.append(
            RegimeSummary(
                jurisdiction=j,
                pack_id=pack_id,
                rules_count=counts[j],
                authorities=authorities,
            ),
        )
    return out


@router.get(
    "/regimes",
    response_model=RegimesList,
    summary="List jurisdictions / authorities advertised by installed rule packs",
)
async def list_regimes(request: Request) -> RegimesList:
    rule_packs: Dict[str, Any] = request.app.state.rule_packs
    regimes: List[RegimeSummary] = []
    for pid, factory in sorted(rule_packs.items()):
        try:
            pack = factory()
        except Exception:  # pragma: no cover - factory user code
            continue
        regimes.extend(_collect_pack_regimes(pid, pack))
    return RegimesList(regimes=regimes)


__all__ = ["router"]
