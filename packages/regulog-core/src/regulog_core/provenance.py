"""Rule-pack content hashing + replayable proof artifacts.

Production deployments need to answer two questions a year after the fact:

1. **Which rule pack was in force when this verdict was emitted?**
   Solved by content-hashing every rule pack into a stable digest and
   embedding the digest in every proof.

2. **Can we reproduce the verdict from the original inputs?**
   Solved by serialising the inputs and verdict as JSON, then re-evaluating
   on demand and asserting the new verdict matches.

This module provides domain-agnostic primitives that any regulog user can
build on. Domain packs can extend them, for example to add
multi-jurisdiction structure on top.
"""

from __future__ import annotations

import hashlib
import json
import uuid
from dataclasses import asdict, is_dataclass
from datetime import datetime, timezone
from enum import Enum
from pathlib import Path
from typing import Any, Dict, Iterable, Mapping, Optional, Sequence

from regulog_core.types import Rule


# ---------------------------------------------------------------------------
# Hashing
# ---------------------------------------------------------------------------

def content_hash_rule_pack(
    *,
    regulations: Sequence[Dict[str, Any]],
    rules: Iterable[Rule] | None = None,
) -> str:
    """Stable SHA-256 digest over (regulation corpus + encoded clauses).

    Either component on its own is insufficient: changing a rule encoding
    without changing the regulation text should produce a new digest, and
    vice versa. The digest is what every emitted proof should embed so a
    replay can detect drift.
    """
    h = hashlib.sha256()
    h.update(json.dumps(list(regulations), sort_keys=True, ensure_ascii=False).encode("utf-8"))
    h.update(b"|")
    if rules is not None:
        encoded = [
            {
                "head": [r.head.predicate, list(r.head.args)],
                "body": [[a.predicate, list(a.args)] for a in r.body],
                "source": r.source,
            }
            for r in rules
        ]
        h.update(json.dumps(encoded, sort_keys=True, ensure_ascii=False).encode("utf-8"))
    return h.hexdigest()


# ---------------------------------------------------------------------------
# Serialisation helpers
# ---------------------------------------------------------------------------

def to_jsonable(obj: Any) -> Any:
    """Recursively convert dataclasses, datetimes, enums and nested containers
    into JSON-safe data."""
    if obj is None or isinstance(obj, (bool, int, float, str)):
        return obj
    if isinstance(obj, datetime):
        if obj.tzinfo is None:
            return obj.replace(tzinfo=timezone.utc).isoformat()
        return obj.astimezone(timezone.utc).isoformat()
    if isinstance(obj, (list, tuple, set, frozenset)):
        return [to_jsonable(x) for x in obj]
    if isinstance(obj, dict):
        return {str(k): to_jsonable(v) for k, v in obj.items()}
    if isinstance(obj, Enum):
        return obj.value
    if is_dataclass(obj):
        return to_jsonable(asdict(obj))
    return str(obj)


# ---------------------------------------------------------------------------
# Proof records
# ---------------------------------------------------------------------------

def new_proof_id(prefix: str = "REGULOG") -> str:
    """A new unique proof identifier: ``<prefix>-<UTC timestamp>-<random suffix>``.

    The id is not derived from the record's content; ``write_proof`` adds a
    ``record_sha256`` content hash for that (see :func:`verify_record`).
    """
    ts = datetime.now(timezone.utc).strftime("%Y%m%d-%H%M%S")
    return f"{prefix}-{ts}-{uuid.uuid4().hex[:8]}"


def make_proof_record(
    *,
    inputs: Dict[str, Any],
    verdict: Dict[str, Any],
    rule_pack_digests: Dict[str, str],
    regulog_version: str = "0.3.0",
    proof_id: str | None = None,
) -> Dict[str, Any]:
    """Build a self-contained, JSON-serialisable proof record.

    ``inputs`` is the application-specific input payload (typically the
    promotion + client + investment for the FCA crypto pack, or whatever
    fingerprint your domain settles on). ``verdict`` is the per-regime
    breakdown including violations, citations and derivation steps.
    ``rule_pack_digests`` keys digests by an identifier you choose
    (jurisdiction code, pack name, etc.).
    """
    return {
        "proof_id": proof_id or new_proof_id(),
        "regulog_version": regulog_version,
        "evaluated_at": datetime.now(timezone.utc).isoformat(),
        "inputs": to_jsonable(inputs),
        "verdict": to_jsonable(verdict),
        "rule_pack_digests": dict(rule_pack_digests),
    }


#: Name of the content-hash field ``write_proof`` adds to every proof record.
RECORD_HASH_FIELD = "record_sha256"


def canonical_json(obj: Any) -> str:
    """Canonical JSON: sorted keys, no insignificant whitespace, not ASCII-escaped.

    The same form carveout uses for its ``decision_id``; hash its UTF-8 bytes.
    """
    return json.dumps(obj, sort_keys=True, separators=(",", ":"), ensure_ascii=False)


def record_sha256(record: Mapping[str, Any]) -> str:
    """SHA-256 (hex) of the canonical JSON of ``record`` without its ``record_sha256`` field."""
    body = {k: v for k, v in record.items() if k != RECORD_HASH_FIELD}
    return hashlib.sha256(canonical_json(body).encode("utf-8")).hexdigest()


def verify_record(record: Mapping[str, Any]) -> Optional[bool]:
    """Check a stored proof record against its own ``record_sha256``.

    Returns ``True`` if the record is intact, ``False`` if any field was changed
    after it was written (or the hash field itself is malformed), and ``None`` if
    the record carries no ``record_sha256`` (records written before regulog added
    it). ``None`` is falsy: treat it as "cannot vouch", not as "intact".

    This shows the record has not been edited since it was written. It does not
    show the verdict reproduces; ``regulog replay`` re-runs it for that.
    """
    if RECORD_HASH_FIELD not in record:
        return None
    claimed = record[RECORD_HASH_FIELD]
    return isinstance(claimed, str) and claimed == record_sha256(record)


#: The ``prev_record_sha256`` of the first record in an unchained genesis.
ZERO_RECORD_SHA256 = "0" * 64


def verify_chain(
    records: Sequence[Mapping[str, Any]],
    *,
    order_by: str | None = None,
    genesis: str | None = None,
) -> Dict[str, Any]:
    """Verify a folder of proof records as a hash chain.

    Records are ordered by ``order_by`` (``seq`` when any record carries it,
    otherwise ``evaluated_at``; an explicit field must be present on every
    record). Each record's own ``record_sha256`` is required and checked as
    with :func:`verify_record`, then each ``prev_record_sha256`` must equal the
    previous record's ``record_sha256``. The first record's link must be 64
    zeros or ``genesis``. Duplicate order values are invalid input with reason
    ``ambiguous order``.

    The returned dict has ``status`` (``valid``, ``tampered`` or ``invalid``),
    ``valid``, ``intact``, the sorted ``records`` with per-record ``status``
    and ``reason``, ``summary`` counts, and the first bad record's details in
    ``first_bad_record`` (also flattened into ``reason``, ``proof_id``,
    ``index`` and ``error``).
    """
    items = list(records)
    chosen = order_by
    if chosen is None:
        chosen = "seq" if items and any("seq" in record for record in items) else "evaluated_at"

    def _result(
        *,
        status: str,
        ordered: list[dict[str, Any]],
        reason: str | None = None,
        error: str | None = None,
    ) -> Dict[str, Any]:
        summary = {"total": len(ordered), "valid": 0, "tampered": 0, "no_hash": 0, "invalid": 0}
        for entry in ordered:
            summary[entry["status"]] += 1
        first_bad = next(
            (entry for entry in ordered if entry["status"] in ("tampered", "invalid")), None
        )
        if reason is None and first_bad is not None:
            reason = first_bad.get("reason")
        if error is None and first_bad is not None:
            error = first_bad.get("error")
        return {
            "status": status,
            "valid": status == "valid",
            "intact": True if status == "valid" else (False if status == "tampered" else None),
            "order_by": chosen,
            "genesis": genesis or ZERO_RECORD_SHA256,
            "records": ordered,
            "summary": summary,
            "reason": reason,
            "error": error,
            "proof_id": first_bad.get("proof_id") if first_bad else None,
            "index": first_bad.get("index") if first_bad else None,
            "first_bad_record": first_bad,
        }

    if not items:
        return _result(status="invalid", ordered=[], reason="no records", error="no records")

    # Validate the shape and ordering fields before sorting.
    prepared: list[tuple[Any, int, Mapping[str, Any], str | None]] = []
    bad_entries: list[dict[str, Any]] = []
    missing_links = [
        rec_index
        for rec_index, item in enumerate(items)
        if not isinstance(item, Mapping) or "prev_record_sha256" not in item
    ]
    for index, record in enumerate(items):
        entry = {
            "proof_id": record.get("proof_id") if isinstance(record, Mapping) else None,
            "input_index": index,
            "stored_record_sha256": (
                record.get(RECORD_HASH_FIELD) if isinstance(record, Mapping) else None
            ),
            "computed_record_sha256": (
                record_sha256(record) if isinstance(record, Mapping) else None
            ),
            "prev_record_sha256": (
                record.get("prev_record_sha256") if isinstance(record, Mapping) else None
            ),
            "status": "invalid",
            "reason": None,
            "error": None,
        }
        if not isinstance(record, Mapping):
            entry["error"] = f"record {index} is not a JSON object"
            bad_entries.append(entry)
            continue
        if missing_links:
            missing = missing_links[0]
            missing_record = items[missing] if isinstance(items[missing], Mapping) else {}
            bad_entries.append(
                {
                    **entry,
                    "proof_id": missing_record.get("proof_id"),
                    "input_index": missing,
                    "error": (
                        f"record {missing} ({missing_record.get('proof_id')}) has no "
                        "prev_record_sha256; --chain requires a hash chain"
                    ),
                    "reason": "missing prev_record_sha256",
                }
            )
            break
        if chosen not in record:
            entry["error"] = (
                f"record {index} ({record.get('proof_id')}) has no {chosen!r} field to order by"
            )
            entry["reason"] = f"missing order field {chosen}"
            bad_entries.append(entry)
            continue
        if record.get(chosen) is None:
            entry["error"] = (
                f"record {index} ({record.get('proof_id')}) has no {chosen!r} value to order by"
            )
            entry["reason"] = f"missing order field {chosen}"
            bad_entries.append(entry)
            continue
        prepared.append((record.get(chosen), index, record, None))

    if bad_entries:
        first = bad_entries[0]
        missing = [
            {
                "index": i,
                "proof_id": (items[i].get("proof_id") if isinstance(items[i], Mapping) else None),
                "input_index": i,
                "stored_record_sha256": (
                    items[i].get(RECORD_HASH_FIELD) if isinstance(items[i], Mapping) else None
                ),
                "computed_record_sha256": (
                    record_sha256(items[i]) if isinstance(items[i], Mapping) else None
                ),
                "prev_record_sha256": (
                    items[i].get("prev_record_sha256") if isinstance(items[i], Mapping) else None
                ),
                "status": "invalid",
                "reason": first.get("reason"),
                "error": first.get("error"),
            }
            for i in range(len(items))
        ]
        return _result(status="invalid", ordered=missing, error=first.get("error"))

    duplicate = None
    for left in range(len(prepared)):
        for right in range(left + 1, len(prepared)):
            if prepared[left][0] == prepared[right][0]:
                duplicate = (prepared[left], prepared[right])
                break
        if duplicate is not None:
            break
    if duplicate is not None:
        left, right = duplicate
        left_index, left_record = left[1], left[2]
        right_index, right_record = right[1], right[2]
        conflict_error = (
            f"records {left_index} ({left_record.get('proof_id')}) and "
            f"{right_index} ({right_record.get('proof_id')}) share {chosen!r} "
            f"value {left[0]!r}; order is ambiguous"
        )
        conflict_indices = {left_index, right_index}
        ordered = []
        for position, (_, original_index, record, _) in enumerate(prepared):
            conflict = original_index in conflict_indices
            ordered.append(
                {
                    "index": position,
                    "input_index": original_index,
                    "proof_id": record.get("proof_id"),
                    "stored_record_sha256": record.get(RECORD_HASH_FIELD),
                    "computed_record_sha256": record_sha256(record),
                    "prev_record_sha256": record.get("prev_record_sha256"),
                    "status": "invalid" if conflict else "valid",
                    "reason": "ambiguous order" if conflict else None,
                    "error": conflict_error if conflict else None,
                }
            )
        return _result(
            status="invalid",
            ordered=ordered,
            reason="ambiguous order",
            error=conflict_error,
        )

    try:
        prepared.sort(key=lambda item: item[0])
    except TypeError:
        ordered = [
            {
                "index": sorted_index,
                "input_index": original_index,
                "proof_id": record.get("proof_id"),
                "stored_record_sha256": record.get(RECORD_HASH_FIELD),
                "computed_record_sha256": record_sha256(record),
                "prev_record_sha256": record.get("prev_record_sha256"),
                "status": "invalid",
                "reason": f"cannot order by {chosen}",
                "error": f"records cannot be ordered by {chosen}: mixed value types",
            }
            for sorted_index, (_, original_index, record, _) in enumerate(prepared)
        ]
        return _result(status="invalid", ordered=ordered, reason=f"cannot order by {chosen}")

    hashes: dict[str, list[int]] = {}
    for sorted_index, (_, _, record, _) in enumerate(prepared):
        digest = record.get(RECORD_HASH_FIELD)
        if isinstance(digest, str):
            hashes.setdefault(digest, []).append(sorted_index)

    ordered: list[dict[str, Any]] = []
    for sorted_index, (_, original_index, record, _) in enumerate(prepared):
        stored = record.get(RECORD_HASH_FIELD)
        computed = record_sha256(record)
        prev = record.get("prev_record_sha256")
        own = verify_record(record)
        entry: dict[str, Any] = {
            "index": sorted_index,
            "input_index": original_index,
            "proof_id": record.get("proof_id"),
            "stored_record_sha256": stored,
            "computed_record_sha256": computed,
            "prev_record_sha256": prev,
            "status": "valid",
            "reason": None,
            "error": None,
        }
        if own is False:
            entry["status"] = "tampered"
            entry["reason"] = "edited"
            entry["error"] = (
                f"record {sorted_index} ({entry['proof_id']}) edited: record_sha256 "
                f"{stored} does not match computed {computed}"
            )
        elif own is None:
            entry["status"] = "invalid"
            entry["reason"] = "no record_sha256"
            entry["error"] = (
                f"record {sorted_index} ({entry['proof_id']}) has no record_sha256"
            )
        elif not isinstance(prev, str):
            entry["status"] = "invalid"
            entry["reason"] = "missing prev_record_sha256"
            entry["error"] = (
                f"record {sorted_index} ({entry['proof_id']}) prev_record_sha256 is not a string"
            )
        elif sorted_index == 0:
            if prev != ZERO_RECORD_SHA256 and prev != genesis:
                if prev in hashes:
                    entry["status"] = "tampered"
                    entry["reason"] = "out of order"
                    entry["error"] = (
                        f"record {sorted_index} ({entry['proof_id']}) out of order: "
                        "prev_record_sha256 points to another record in the folder"
                    )
                else:
                    expected = genesis or ZERO_RECORD_SHA256
                    entry["status"] = "tampered"
                    entry["reason"] = "genesis mismatch"
                    entry["error"] = (
                        f"record {sorted_index} ({entry['proof_id']}) genesis mismatch: "
                        f"prev_record_sha256 {prev} is not {ZERO_RECORD_SHA256} or {expected}"
                    )
        else:
            previous = ordered[-1]
            expected_prev = previous["stored_record_sha256"]
            if prev != expected_prev:
                if prev in hashes:
                    entry["status"] = "tampered"
                    entry["reason"] = "out of order"
                    entry["error"] = (
                        f"record {sorted_index} ({entry['proof_id']}) out of order: "
                        "prev_record_sha256 points to another record in the folder"
                    )
                else:
                    entry["status"] = "tampered"
                    entry["reason"] = "missing link"
                    entry["error"] = (
                        f"record {sorted_index} ({entry['proof_id']}) missing link: "
                        f"prev_record_sha256 {prev} does not match previous record "
                        f"({previous['proof_id']}) {expected_prev}"
                    )
        ordered.append(entry)

    if any(entry["status"] == "tampered" for entry in ordered):
        status = "tampered"
    elif any(entry["status"] == "invalid" for entry in ordered):
        status = "invalid"
    else:
        status = "valid"
    return _result(status=status, ordered=ordered)


def write_proof(record: Dict[str, Any], directory: Path | str) -> Path:
    """Persist a proof record as ``<proof_id>.json`` in ``directory``.

    The file carries a ``record_sha256`` field over the record's canonical JSON
    (any existing value is replaced), so :func:`verify_record` can later detect
    edits. The same value is set on ``record``, so the in-memory record matches
    the file.
    """
    directory = Path(directory)
    directory.mkdir(parents=True, exist_ok=True)
    path = directory / f"{record['proof_id']}.json"
    # Round-trip through JSON first so the hash is over exactly what is read back
    # (tuples become lists, non-string keys become strings).
    body = json.loads(json.dumps({k: v for k, v in record.items() if k != RECORD_HASH_FIELD}))
    body[RECORD_HASH_FIELD] = record_sha256(body)
    record[RECORD_HASH_FIELD] = body[RECORD_HASH_FIELD]
    path.write_text(json.dumps(body, indent=2, sort_keys=False))
    return path


def read_proof(path: Path | str) -> Dict[str, Any]:
    """Read a proof record from disk."""
    return json.loads(Path(path).read_text())


__all__ = [
    "content_hash_rule_pack",
    "to_jsonable",
    "new_proof_id",
    "make_proof_record",
    "write_proof",
    "read_proof",
    "RECORD_HASH_FIELD",
    "canonical_json",
    "record_sha256",
    "verify_record",
    "verify_chain",
    "ZERO_RECORD_SHA256",
]
