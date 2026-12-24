"""Map a carveout ``Decision`` onto regulog's verdict (``regulog.verdict/v1``).

=============== ===============================================================
carveout        regulog
=============== ===============================================================
compliant       ``released``
violation       ``blocked``; one violation per finding that counts, citing its
                provisions
escalate        ``escalated``; the unknown facts and the marked carve-outs are
                the escalation reasons
not_applicable  ``escalated``: "pack does not apply; not evidence of compliance"
=============== ===============================================================

Only ``compliant`` is ever released. Provision citations are copied unchanged
from the pack's corpus: provision id, source, sha256 and verbatim text.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Dict, List, Optional

from regulog_core import ComplianceResult

#: The caveat every carveout-backed verdict carries.
CAVEAT = (
    "carveout rule packs are drafts with no legal review: a verdict shows what the draft "
    "rules say about the facts given, not legal advice."
)

NOT_APPLICABLE_REASON = "pack does not apply; not evidence of compliance"


@dataclass
class CarveoutComplianceResult(ComplianceResult):
    """A :class:`regulog_core.ComplianceResult` with the carveout evidence attached.

    ``carveout`` holds the decision record, its ``decision_id`` and
    ``pack_digest``, the facts and where they came from, and every cited
    provision with its verbatim text. It is an extra key in ``to_dict()``;
    every ``regulog.verdict/v1`` field keeps its meaning.
    """

    carveout: Dict[str, Any] = field(default_factory=dict)

    def extensions(self) -> Dict[str, Any]:
        """Backend evidence for framework adapters, including released decisions."""
        return {"carveout": self.carveout}


def provision(pack: Any, cite: Any, *, rule: Optional[str] = None, kind: Optional[str] = None,
              via: Optional[str] = None) -> Dict[str, Any]:
    """A cited provision as stored in the pack's corpus, unchanged."""
    cid = cite.id if hasattr(cite, "id") else str(cite)
    pinned = cite.sha256 if hasattr(cite, "sha256") else None
    corpus = getattr(pack, "corpus_index", None)
    prov = corpus.get(cid) if corpus is not None else None
    out: Dict[str, Any] = {"provision_id": cid, "sha256": pinned}
    if rule is not None:
        out["rule"] = rule
    if kind is not None:
        out["kind"] = kind
    out["pack"] = getattr(pack, "pack", None)
    if via is not None:
        out["via"] = via
    if prov is None:
        out.update({"source": None, "text": None, "sha256_verified": False,
                    "note": "provision not found in the pack's corpus"})
        return out
    text = prov.text if prov.store_text else None
    computed = prov.computed_sha256() if prov.store_text else None
    out.update({
        "source": prov.source,
        "doc": prov.doc,
        "heading": prov.heading,
        "text": text,
        "source_url": prov.source_url,
        "as_of": prov.as_of,
        "licence": prov.licence,
        # The sha256 carveout pinned in the finding matches the text shipped here.
        "sha256_verified": bool(pinned and computed and pinned == computed),
    })
    if prov.licence and "paraphrase" in prov.licence:
        out["note"] = ("this provision is a paraphrase fixture in carveout's corpus, "
                       "not verbatim text")
    return out


def _counts(decision: Any, finding: Any) -> bool:
    """Whether a violation finding counts towards ``violation`` (carveout's rule)."""
    return finding.rule_status == "approved" or not decision.require_approved


def _pack_rule(pack: Any, rule_id: str) -> Any:
    try:
        return pack.rule(rule_id)
    except KeyError:
        return None


def _findings(pack: Any, decision: Any, via: Optional[str] = None) -> List[Dict[str, Any]]:
    """Every finding of ``decision`` (and of its delegated packs), with citations."""
    out: List[Dict[str, Any]] = []
    for f in decision.findings:
        rule = _pack_rule(pack, f.rule)
        out.append({
            "rule": f.rule,
            "title": rule.title if rule is not None else None,
            "kind": f.kind,
            "counts": f.kind == "violation" and _counts(decision, f),
            "rule_status": f.rule_status,
            "pack": decision.pack,
            "decision_id": decision.decision_id,
            "via": via,
            "unknown_facts": list(f.unknown_facts),
            "marked_exceptions": list(f.marked_exceptions),
            "escalated_packs": list(f.escalated_packs),
            "provisions": [provision(pack, c, rule=f.rule, kind=f.kind, via=via)
                           for c in f.cites],
        })
    for pid, sub in sorted(decision.sub_decisions.items()):
        sub_pack = pack.delegates.get(pid) if hasattr(pack, "delegates") else None
        if sub_pack is not None:
            out.extend(_findings(sub_pack, sub, via=pid))
    return out


def _considered(pack: Any, decision: Any) -> List[str]:
    ids: List[str] = []
    for rid in decision.rule_ids_evaluated:
        rule = _pack_rule(pack, rid)
        for cid in (rule.cites if rule is not None else []):
            if cid not in ids:
                ids.append(cid)
    return ids


def _quote(provisions: List[Dict[str, Any]]) -> str:
    """The first cited provision with text, joined with its sub-provisions cited right
    after it (s21(1) then s21(1)(a)), so the quote reads as one sentence."""
    first = next((i for i, p in enumerate(provisions) if p.get("text")), None)
    if first is None:
        return ""
    head = provisions[first]
    parts = [head["text"]]
    for p in provisions[first + 1:]:
        if not (p["provision_id"].startswith(head["provision_id"] + "(") and p.get("text")):
            break
        parts.append(p["text"])
    return f' {head["provision_id"]}: "{" ".join(parts)}"'


def _violation(f: Dict[str, Any]) -> Dict[str, Any]:
    quote = _quote(f["provisions"])
    via = f" (via delegated pack {f['via']})" if f["via"] else ""
    return {
        "predicate": f"carveout:{f['rule']}",
        "args": [f["pack"]],
        "message": (f"{f['rule']}: violation{via}. {f['title'] or ''}.{quote} "
                    f"(carveout {f['pack']}, {f['rule_status']} rule; "
                    f"decision_id {f['decision_id']})"),
        "regulation_ids": [p["provision_id"] for p in f["provisions"]],
        "backend": "carveout",
        "rule": f["rule"],
        "rule_status": f["rule_status"],
        "pack": f["pack"],
        "decision_id": f["decision_id"],
        "provisions": f["provisions"],
    }


def _escalation_reasons(decision: Any, findings: List[Dict[str, Any]],
                        book: Any) -> List[str]:
    reasons: List[str] = []
    verdict = decision.verdict.value
    if verdict == "not_applicable":
        reasons.append(NOT_APPLICABLE_REASON)
    unknown: List[str] = list(decision.scope_unknown_facts)
    marked: List[str] = []
    for f in findings:
        if f["via"]:
            continue
        for name in f["unknown_facts"]:
            if name not in unknown:
                unknown.append(name)
        for ex in f["marked_exceptions"]:
            tag = f"{f['rule']}#{ex}"
            if tag not in marked:
                marked.append(tag)
    if unknown:
        reasons.append("unknown facts (supply them to decide): " + ", ".join(sorted(unknown)))
    if marked:
        reasons.append("carve-outs marked but not encoded (a person must review): "
                       + ", ".join(marked))
    for f in findings:
        if not f["via"] and f["kind"] == "violation" and not f["counts"]:
            reasons.append(f"{f['rule']}: the {f['rule_status']} rule finds a violation, but "
                           "only approved rules count (require_approved), so carveout "
                           "escalates")
    for c in getattr(book, "conflicts", []):
        reasons.append(f"conflicting values for {c['fact']}; left unknown")
    reasons.extend(f"carveout: {r}" for r in decision.reasons)
    reasons.append(f"carveout {decision.pack} decision_id {decision.decision_id}")
    return reasons


def map_decision(
    pack: Any,
    decision: Any,
    book: Any,
    *,
    proof_id: str,
    carveout_version: str,
    extra_audit: Optional[List[str]] = None,
) -> CarveoutComplianceResult:
    """Turn a carveout ``Decision`` into a :class:`CarveoutComplianceResult`."""
    verdict = decision.verdict.value
    findings = _findings(pack, decision)
    record = decision.to_record()
    compliant = decision.is_compliant()  # True only for "compliant"

    violations: List[Dict[str, Any]] = []
    reasons: List[str] = []
    if verdict == "compliant":
        regulog_verdict = "released"
    elif verdict == "violation":
        regulog_verdict = "blocked"
        top_counts = [f for f in findings if not f["via"] and f["counts"]]
        delegated = [f for f in findings if f["via"] and f["kind"] == "violation"]
        violations = [_violation(f) for f in top_counts + delegated]
        # Each violation message carries the decision_id; nothing is escalated.
    else:  # escalate, not_applicable
        regulog_verdict = "escalated"
        reasons = _escalation_reasons(decision, findings, book)

    if regulog_verdict == "released" and book.conflicts:
        # Inconsistent inputs are not released, even when the conflicting fact did not
        # matter to the pack: a person should see that the sources disagree.
        regulog_verdict, compliant = "escalated", False
        reasons = [f"conflicting values for {c['fact']}; left unknown" for c in book.conflicts]
        reasons.append(f"carveout {decision.pack} decision_id {decision.decision_id}")
    if regulog_verdict == "released" and not compliant:  # unreachable; last line of defence
        regulog_verdict = "escalated"
        reasons = ["carveout result could not be confirmed as compliant"]

    cited: List[str] = []
    for v in violations:
        for rid in v["regulation_ids"]:
            if rid not in cited:
                cited.append(rid)

    scope_cites = []
    if verdict == "not_applicable" or decision.scope_unknown_facts:
        scope_cites = [provision(pack, cid) for cid in getattr(pack, "scope_cites", [])]

    counts = book.to_dict()["counts"]
    audit = [
        f"carveout {carveout_version}: pack {decision.pack} v{decision.pack_version} "
        f"(pack_digest {decision.pack_digest[:16]}...), require_approved="
        f"{str(decision.require_approved).lower()}",
        f"facts: {counts['supplied']} supplied, {counts['extracted']} extracted, "
        f"{counts['conflicts']} conflicting, {counts['unknown']} unknown of "
        f"{counts['declared']} declared",
        f"carveout verdict {verdict} -> regulog {regulog_verdict}",
        CAVEAT,
    ] + list(extra_audit or [])

    steps = [{
        "derived": f"{f['kind']}({f['rule']})",
        "rule": f["title"] or f["rule"],
        "substitution": {},
        "regulation_ids": [p["provision_id"] for p in f["provisions"]],
        "pack": f["pack"],
        "via": f["via"],
    } for f in findings]

    return CarveoutComplianceResult(
        compliant=bool(compliant and regulog_verdict == "released"),
        verdict=regulog_verdict,
        violations=violations,
        escalation_required=regulog_verdict == "escalated",
        escalation_reasons=reasons,
        regulations_cited=cited,
        regulations_considered=_considered(pack, decision),
        derivation_steps=steps,
        audit_trail=audit,
        engines_run=["carveout"],
        engines_consistent=None,
        proof_id=proof_id,
        carveout={
            "backend": "carveout",
            "carveout_version": carveout_version,
            "pack": decision.pack,
            "pack_version": decision.pack_version,
            "pack_digest": decision.pack_digest,
            "require_approved": decision.require_approved,
            "verdict": verdict,
            "decision_id": decision.decision_id,
            "decision": record,
            "facts": book.to_dict(),
            "findings": findings,
            "scope_citations": scope_cites,
            "caveat": CAVEAT,
        },
    )


def error_result(reason: str, *, proof_id: str, pack_id: str, book: Any = None,
                 carveout_version: Optional[str] = None) -> CarveoutComplianceResult:
    """A fail-closed result for a check carveout could not decide."""
    return CarveoutComplianceResult(
        compliant=False,
        verdict="escalated",
        escalation_required=True,
        escalation_reasons=[f"carveout could not decide: {reason}"],
        audit_trail=[f"carveout pack {pack_id}: no decision ({reason})", CAVEAT],
        engines_run=["carveout"],
        proof_id=proof_id,
        carveout={
            "backend": "carveout",
            "carveout_version": carveout_version,
            "pack": pack_id,
            "verdict": None,
            "decision_id": None,
            "error": reason,
            "facts": book.to_dict() if book is not None else None,
            "caveat": CAVEAT,
        },
    )


__all__ = [
    "CAVEAT",
    "CarveoutComplianceResult",
    "NOT_APPLICABLE_REASON",
    "error_result",
    "map_decision",
    "provision",
]
