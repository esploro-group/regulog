"""OpenBB OBBject extension that writes a regulog proof record per command output.

This extension is intentionally **not** registered as an
``openbb_obbject_extension`` entry point in the default ``regulog-integrations``
install, and importing this module never constructs an OpenBB ``Extension``
instance. That avoids triggering OpenBB's ``allow_on_command_output`` error in
environments where ``openbb-core`` is installed with default settings.

Setup (explicit opt-in)
-----------------------
1. Install the optional extra from the regulog checkout root::

       uv sync --frozen --package regulog-integrations --extra openbb

2. Enable command output hooks in OpenBB's ``system_settings.json`` (or set
   ``OPENBB_ALLOW_ON_COMMAND_OUTPUT=true``)::

       {
         "allow_on_command_output": true
       }

3. Call :func:`create_extension` to instantiate and attach the ``regulog``
   OBBject extension explicitly::

       from regulog_integrations.openbb import create_extension

       ext = create_extension()

4. Optionally set ``REGULOG_OPENBB_PROOF_DIR`` to choose where proof record JSON
   files are written (defaults to ``regulog-openbb-proofs`` in the current
   working directory).

Limitations
-----------
- Each OpenBB command writes a **separate** proof record JSON file; records are
  **not** hash-chained.
- Raw result rows are never stored in the proof record. Results are hashed as
  SHA-256 over canonical JSON (``canonical-json-sorted-keys-utf8``: UTF-8
  encoded, ``sort_keys=True``, compact separators ``(",", ":")``,
  ``ensure_ascii=False``).
"""

from __future__ import annotations

import hashlib
import json
import os
from collections.abc import Mapping
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from regulog_core.provenance import make_proof_record, to_jsonable, write_proof

try:
    from openbb_core.app.model.extension import Extension

    OPENBB_AVAILABLE = True
except ImportError:
    Extension = None  # type: ignore[assignment,misc]
    OPENBB_AVAILABLE = False

_INSTALL_HINT = (
    "OpenBB integration requires the openbb extra. "
    "From the regulog checkout root, run: "
    "uv sync --frozen --package regulog-integrations --extra openbb"
)

#: Environment variable configuring where proof record JSON files are written.
PROOF_DIR_ENV = "REGULOG_OPENBB_PROOF_DIR"

#: Default directory for proof records when :data:`PROOF_DIR_ENV` is unset.
DEFAULT_PROOF_DIR = Path("regulog-openbb-proofs")

#: Named canonical serialization used before SHA-256 hashing command results.
CANONICAL_FORM = "canonical-json-sorted-keys-utf8"

#: Hash algorithm recorded alongside every results digest.
HASH_ALGORITHM = "sha256"


def _normalize_for_json(obj: Any) -> Any:
    """Recursively normalize Pydantic models and containers into JSON-safe data."""
    if hasattr(obj, "model_dump") and callable(obj.model_dump):
        return _normalize_for_json(obj.model_dump(mode="json"))
    if isinstance(obj, Mapping):
        return {str(k): _normalize_for_json(v) for k, v in obj.items()}
    if isinstance(obj, (list, tuple, set, frozenset)):
        return [_normalize_for_json(x) for x in obj]
    return to_jsonable(obj)


def canonical_results_json(results: Any) -> str:
    """Serialize command results using :data:`CANONICAL_FORM`."""
    return json.dumps(
        _normalize_for_json(results),
        sort_keys=True,
        separators=(",", ":"),
        ensure_ascii=False,
    )


def hash_results(results: Any) -> str:
    """Return the SHA-256 hex digest of :func:`canonical_results_json`."""
    return hashlib.sha256(canonical_results_json(results).encode("utf-8")).hexdigest()


def resolve_proof_dir(proof_dir: Path | str | None = None) -> Path:
    """Resolve the proof output directory from argument, env var, or default."""
    if proof_dir is not None:
        return Path(proof_dir)
    configured = os.environ.get(PROOF_DIR_ENV)
    if configured:
        return Path(configured)
    return DEFAULT_PROOF_DIR


def _extract_metadata(obbject: Any) -> tuple[str | None, dict[str, Any], str]:
    """Extract ``(route, parameters, timestamp)`` from an ``OBBject``-like object."""
    extra = getattr(obbject, "extra", None)
    metadata: Any = None
    if isinstance(extra, Mapping):
        metadata = extra.get("metadata")
    elif extra is not None:
        metadata = getattr(extra, "metadata", None)

    route: str | None = None
    parameters: dict[str, Any] = {}
    timestamp: Any = None

    if metadata is not None:
        if hasattr(metadata, "model_dump") and callable(metadata.model_dump):
            meta_dict = metadata.model_dump(mode="json")
        elif isinstance(metadata, Mapping):
            meta_dict = dict(metadata)
        else:
            meta_dict = {
                "route": getattr(metadata, "route", None),
                "arguments": getattr(metadata, "arguments", None),
                "timestamp": getattr(metadata, "timestamp", None),
            }
        route = meta_dict.get("route")
        raw_args = meta_dict.get("arguments")
        if isinstance(raw_args, Mapping):
            parameters = _normalize_for_json(dict(raw_args))
        timestamp = meta_dict.get("timestamp")

    if timestamp is None:
        timestamp_str = datetime.now(timezone.utc).isoformat()
    else:
        timestamp_str = str(to_jsonable(timestamp))

    return route, parameters, timestamp_str


def build_command_proof_record(obbject: Any) -> dict[str, Any]:
    """Build a regulog proof record for an OpenBB command output.

    Stores route, parameters, provider, timestamp, and the SHA-256 digest of
    the canonicalized results. Raw result rows are never stored.
    """
    route, parameters, timestamp = _extract_metadata(obbject)
    provider = getattr(obbject, "provider", None)
    results_sha256 = hash_results(getattr(obbject, "results", None))

    return make_proof_record(
        inputs={
            "route": route,
            "parameters": parameters,
            "provider": provider,
            "timestamp": timestamp,
            "results_sha256": results_sha256,
            "hash_algorithm": HASH_ALGORITHM,
            "canonical_form": CANONICAL_FORM,
        },
        verdict={
            "kind": "openbb_command_output",
            "route": route,
            "provider": provider,
            "results_sha256": results_sha256,
            "hash_algorithm": HASH_ALGORITHM,
            "canonical_form": CANONICAL_FORM,
            "timestamp": timestamp,
        },
        rule_pack_digests={},
    )


def record_command_output(
    obbject: Any,
    proof_dir: Path | str | None = None,
) -> Path:
    """Write a standalone proof record JSON file for an OpenBB command output."""
    record = build_command_proof_record(obbject)
    return write_proof(record, resolve_proof_dir(proof_dir))


def create_extension(proof_dir: Path | str | None = None) -> Any:
    """Create and return the opt-in OpenBB OBBject extension.

    Raises :class:`ImportError` with an install hint when ``openbb-core`` is
    not installed. OpenBB itself enforces ``allow_on_command_output`` when
    constructing the ``Extension`` instance.
    """
    if not OPENBB_AVAILABLE or Extension is None:
        raise ImportError(_INSTALL_HINT)

    extension = Extension(name="regulog", on_command_output=True, immutable=True)

    @extension.obbject_accessor
    def regulog(obbject: Any) -> None:
        """OpenBB post-execution hook writing a proof record for each command."""
        record_command_output(obbject, proof_dir=proof_dir)

    return extension


__all__ = [
    "CANONICAL_FORM",
    "DEFAULT_PROOF_DIR",
    "HASH_ALGORITHM",
    "OPENBB_AVAILABLE",
    "PROOF_DIR_ENV",
    "build_command_proof_record",
    "canonical_results_json",
    "create_extension",
    "hash_results",
    "record_command_output",
    "resolve_proof_dir",
]
