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
]
