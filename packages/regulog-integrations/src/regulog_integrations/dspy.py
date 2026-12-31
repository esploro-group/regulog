"""Record DSPy tool calls and LM calls as regulog proof records.

DSPy 3.5+ ships a callback API (`dspy.utils.callback.BaseCallback`, set with
``dspy.configure(callbacks=[...])``) with ``on_tool_start/on_tool_end`` and
``on_lm_start/on_lm_end`` handlers. Callbacks fit recording but not gating:
DSPy logs and swallows exceptions raised inside a callback handler, so a
refusal cannot stop the call from here. This adapter therefore *records*
only. To block a refused tool call, wrap the tool with
:func:`guard_tool`, which puts :meth:`ComplianceGate.guard` around the
tool's function before DSPy ever sees a result.

Because DSPy swallows callback errors, a sink or recorder failure here is
logged and counted on ``callback.dropped`` — it never raises. A recorder
that must never miss a record has to be checked afterwards with
``regulog verify-record --chain`` over the written proofs.

From the regulog checkout root:
``uv sync --frozen --package regulog-integrations --extra dspy``
"""

from __future__ import annotations

import hashlib
import json
import logging
from pathlib import Path
from typing import Any, Optional

from regulog_core.provenance import ZERO_RECORD_SHA256, make_proof_record, write_proof
from regulog_integrations.base import ComplianceGate

try:
    from dspy.utils.callback import BaseCallback

    DSPY_AVAILABLE = True
except Exception:  # pragma: no cover - dspy is optional
    BaseCallback = object  # type: ignore[assignment,misc]
    DSPY_AVAILABLE = False

_INSTALL_HINT = (
    "DSPy requires Python 3.10+ and the dspy extra. From the regulog checkout "
    "root, run: uv sync --frozen --package regulog-integrations --extra dspy"
)

logger = logging.getLogger(__name__)

#: Name of the exact digest recipe behind ``arguments_sha256``: SHA-256 over
#: the UTF-8 bytes of the argument JSON with sorted keys, compact separators
#: and non-ASCII characters kept as UTF-8. Any change to those bytes gets a
#: new name.
CANONICAL_ARGUMENTS_FORM = "sha256/json-sorted-compact-utf8/v1"


def canonical_arguments(value: Any) -> str:
    """Serialize arguments in the form named by ``CANONICAL_ARGUMENTS_FORM``."""
    return json.dumps(value, sort_keys=True, separators=(",", ":"), ensure_ascii=False)


def _outputs_text(outputs: Any) -> Optional[str]:
    """The visible text of an LM call's outputs; ``None`` when there is none.

    DSPy's call view differs by entry point: a string prompt returns a list
    of strings or dicts, a ``Request`` returns a ``Response`` whose message
    carries typed parts. Both are handled here without importing dspy types.
    """
    if outputs is None:
        return None
    parts: list[str] = []

    def _push(value: Any) -> None:
        if isinstance(value, str):
            parts.append(value)
        elif isinstance(value, dict) and isinstance(value.get("text"), str):
            parts.append(value["text"])

    if isinstance(outputs, (str, dict)):
        _push(outputs)
    elif isinstance(outputs, list):
        for item in outputs:
            if isinstance(item, (str, dict)):
                _push(item)
                continue
            message = getattr(item, "message", None)
            for part in getattr(message, "parts", None) or ():
                _push(getattr(part, "text", None))
    else:
        message = getattr(outputs, "message", None)
        for part in getattr(message, "parts", None) or ():
            _push(getattr(part, "text", None))
    return "\n".join(parts) if parts else None


class RegulogDSPyCallback(BaseCallback):  # type: ignore[misc,valid-type]
    """Record every DSPy tool call and LM call as a regulog proof record.

    Pass ``proof_dir=`` to also write one JSON file per record, chained by
    ``prev_record_sha256`` so ``regulog verify-record --chain`` can later
    prove nothing was dropped or edited. Pass ``sink=`` (a callable taking a
    record) to send records anywhere else.

    Records never carry tool arguments, prompt or response text. With
    ``include_lm_text=True`` the LM record adds the visible output text;
    the prompt stays out either way.
    """

    def __init__(
        self,
        proof_dir: Optional[Path | str] = None,
        include_lm_text: bool = False,
        sink: Optional[Any] = None,
    ) -> None:
        if not DSPY_AVAILABLE:
            raise ImportError(_INSTALL_HINT)
        self.proof_dir = proof_dir
        self.include_lm_text = include_lm_text
        self.sink = sink
        self.records: list[dict[str, Any]] = []
        #: Records a sink or the writer failed to take; never raised, per DSPy.
        self.dropped = 0
        self._pending: dict[str, dict[str, Any]] = {}
        self._last_written_sha256: Optional[str] = None

    # -- tool calls ---------------------------------------------------------

    def on_tool_start(self, call_id: str, instance: Any, inputs: dict[str, Any]) -> None:
        try:
            arguments = canonical_arguments(inputs or {})
            self._pending[call_id] = {
                "kind": "tool_call",
                "call_id": call_id,
                "tool": getattr(instance, "name", None) or type(instance).__name__,
                "arguments_sha256": hashlib.sha256(arguments.encode("utf-8")).hexdigest(),
            }
        except Exception as exc:
            self._pending.pop(call_id, None)
            logger.warning(
                "regulog DSPy recorder could not digest tool inputs: %s", type(exc).__name__
            )

    def on_tool_end(
        self, call_id: str, outputs: Any, exception: BaseException | None = None
    ) -> None:
        pending = self._pending.pop(call_id, None)
        if pending is None:
            return
        pending["outcome"] = "error" if exception is not None else "ok"
        pending["exception_class"] = type(exception).__name__ if exception is not None else None
        self._emit(pending)

    # -- LM calls -----------------------------------------------------------

    def on_lm_start(self, call_id: str, instance: Any, inputs: dict[str, Any]) -> None:
        # Deliberately not stored: inputs hold the prompt. The instance is
        # kept by reference only, so token usage can be read back after the
        # call from the LM's own history.
        self._pending[call_id] = {
            "kind": "lm_call",
            "call_id": call_id,
            "model": getattr(instance, "model", None),
            "lm": instance,
        }

    def on_lm_end(self, call_id: str, outputs: Any, exception: BaseException | None = None) -> None:
        pending = self._pending.pop(call_id, None)
        if pending is None:
            return
        pending["outcome"] = "error" if exception is not None else "ok"
        pending["exception_class"] = type(exception).__name__ if exception is not None else None
        pending["usage"] = self._usage(pending.get("lm"))
        pending.pop("lm", None)
        if self.include_lm_text:
            pending["text"] = _outputs_text(outputs)
        self._emit(pending)

    def _usage(self, instance: Any) -> Optional[dict[str, Any]]:
        """Token usage for one LM call, when DSPy exposes it; never raises.

        DSPy keeps usage on the LM's history entry, not on the callback's
        outputs, so this is best effort and ``None`` when unavailable.
        """
        try:
            entry = (getattr(instance, "history", None) or [])[-1]
            usage = entry.get("usage") if isinstance(entry, dict) else None
            return usage if isinstance(usage, dict) and usage else None
        except Exception:
            return None

    # -- record emission ----------------------------------------------------

    def _emit(self, pending: dict[str, Any]) -> None:
        try:
            kind = pending.pop("kind")
            if kind == "tool_call":
                inputs = {
                    "tool": pending["tool"],
                    "arguments_sha256": pending["arguments_sha256"],
                    "arguments_canonical_form": CANONICAL_ARGUMENTS_FORM,
                    "call_id": pending.get("call_id"),
                }
            else:
                inputs = {"model": pending.get("model"), "call_id": pending.get("call_id")}
                if pending.get("usage"):
                    inputs["usage"] = pending["usage"]
            verdict = {
                "kind": kind,
                "outcome": pending["outcome"],
                "exception_class": pending["exception_class"],
            }
            if self.include_lm_text and pending.get("text") is not None:
                verdict["text"] = pending["text"]
            record = make_proof_record(
                inputs=inputs,
                verdict=verdict,
                rule_pack_digests={},
            )
            record["prev_record_sha256"] = self._last_written_sha256 or ZERO_RECORD_SHA256
            if self.sink is not None:
                self.sink(record)
            if self.proof_dir is not None:
                write_proof(record, self.proof_dir)
            self._last_written_sha256 = record.get("record_sha256") or record["prev_record_sha256"]
            self.records.append(record)
        except Exception as exc:
            self.dropped += 1
            logger.warning(
                "regulog DSPy recorder dropped a %s record: %s",
                pending.get("kind", "record"),
                type(exc).__name__,
            )


def guard_tool(gate: ComplianceGate, tool: Any) -> Any:
    """Wrap a ``dspy.Tool``'s function with ``ComplianceGate.guard``.

    Callbacks cannot block in DSPy (exceptions in handlers are logged and
    swallowed), so blocking happens at the tool: the wrapped function only
    runs when the gate releases the call. On a block the tool returns the
    formatted verdict text instead (or raises ``ComplianceBlocked`` when the
    gate was built with ``on_block="raise"``).
    """
    tool.func = gate.guard(tool.func)
    return tool


__all__ = [
    "CANONICAL_ARGUMENTS_FORM",
    "DSPY_AVAILABLE",
    "RegulogDSPyCallback",
    "canonical_arguments",
    "guard_tool",
]
