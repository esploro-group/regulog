"""Optional LLM fact extractor (route c). Off unless you add it, and only runs with a key.

:class:`LLMFactExtractor` asks a model, with a structured-output JSON schema
built from the pack's declared facts, for the facts the text *clearly states*,
each with a verbatim quote as evidence. Its output is then checked:

* a fact whose quote is not found verbatim in the text is dropped;
* a value of the wrong type for the pack is dropped;
* it never reads the client profile (the deterministic extractor does that).

Facts it keeps are labelled ``llm:<provider>:<model> (unverified)`` in the
record, and a proof replay reuses them rather than calling the model again.
It requires an API key or explicit local endpoint and the ``openai`` package
(``regulog-carveout[llm]``); otherwise it contributes nothing and
says so. Tests never call a model: they inject ``complete=``.

Use it to draft facts for a person to confirm, not as the source of truth:
the recommended production route is supplying facts directly.
"""

from __future__ import annotations

import json
import os
import re
from typing import Any, Callable, Dict, List, Mapping, Optional

from regulog_core.model_endpoint import local_endpoint

from regulog_core import ClientProfile

from regulog_carveout.facts import ExtractedFact, valid_value

Complete = Callable[[str, Dict[str, Any]], Mapping[str, Any]]

PROMPT = """You extract facts for a compliance check from a message an AI agent wants to send.
Return only facts that the message itself clearly states. For each fact, quote the exact words
of the message that establish it ("evidence" must be copied verbatim from the message). If the
message does not clearly establish a fact, leave it out: an omitted fact is treated as unknown,
which is safe. Never guess, never assume a default, never use outside knowledge about the sender.

Values: "true" or "false" for bool facts, a whole number for int facts, one of the listed values
for enum facts.

Facts you may return:
{facts}

Message:
<<<
{text}
>>>"""


def schema_for(specs: Mapping[str, Any]) -> Dict[str, Any]:
    """The structured-output JSON schema for a pack's facts."""
    return {
        "type": "object",
        "properties": {
            "facts": {
                "type": "array",
                "items": {
                    "type": "object",
                    "properties": {
                        "name": {"type": "string", "enum": sorted(specs)},
                        "value": {"type": "string"},
                        "evidence": {"type": "string"},
                    },
                    "required": ["name", "value", "evidence"],
                    "additionalProperties": False,
                },
            },
        },
        "required": ["facts"],
        "additionalProperties": False,
    }


def _describe(specs: Mapping[str, Any]) -> str:
    lines = []
    for name, spec in sorted(specs.items()):
        kind = spec.type if spec.type != "enum" else "enum " + "|".join(spec.values or [])
        doc = " ".join((spec.doc or "").split())
        lines.append(f"- {name} ({kind}): {doc}")
    return "\n".join(lines)


def _coerce(spec: Any, raw: str) -> Any:
    raw = str(raw).strip()
    if spec.type == "bool":
        return {"true": True, "false": False}.get(raw.lower())
    if spec.type == "int":
        return int(raw) if re.fullmatch(r"-?\d+", raw) else None
    return raw


def _norm(s: str) -> str:
    return " ".join(s.replace("’", "'").split()).lower()


def openai_complete(model: str) -> Complete:
    """A ``complete`` function using OpenAI structured outputs (needs ``openai``)."""
    from openai import OpenAI

    base_url = os.environ.get("OPENAI_BASE_URL", "")
    if local_endpoint(base_url):
        import httpx

        client = OpenAI(
            api_key=os.environ.get("OPENAI_API_KEY") or "local-placeholder", base_url=base_url,
            http_client=httpx.Client(trust_env=False, follow_redirects=False),
        )
    else:
        client = OpenAI()

    def complete(prompt: str, schema: Dict[str, Any]) -> Mapping[str, Any]:
        resp = client.chat.completions.create(
            model=model,
            temperature=0,
            messages=[{"role": "user", "content": prompt}],
            response_format={"type": "json_schema",
                             "json_schema": {"name": "facts", "schema": schema, "strict": True}},
        )
        if not getattr(resp, "choices", None):
            raise ValueError("model response has no choices")
        choice = resp.choices[0]
        message = getattr(choice, "message", None)
        refusal = getattr(message, "refusal", None)
        if refusal:
            raise ValueError(f"refused: {refusal}")
        finish_reason = getattr(choice, "finish_reason", None)
        if finish_reason not in (None, "stop"):
            raise ValueError(f"incomplete model response: {finish_reason}")
        content = getattr(message, "content", None)
        if not isinstance(content, str) or not content.strip():
            raise ValueError("empty model content")
        return json.loads(content)

    return complete


def llm_configured() -> bool:
    """Require the SDK and either a key or an explicit local endpoint."""
    if not (os.environ.get("OPENAI_API_KEY") or local_endpoint(os.environ.get("OPENAI_BASE_URL", ""))):
        return False
    try:
        import openai  # noqa: F401
    except ImportError:
        return False
    return True


class LLMFactExtractor:
    """Route (c): facts drafted by a language model, kept only with verbatim evidence."""

    deterministic = False

    def __init__(self, model: Optional[str] = None, *, complete: Optional[Complete] = None,
                 provider: str = "openai") -> None:
        model = model or os.environ.get("REGULOG_LLM_MODEL")
        if complete is None and local_endpoint(os.environ.get("OPENAI_BASE_URL", "")) and not (model or "").strip():
            raise ValueError("Specify model or REGULOG_LLM_MODEL for local fact extraction")
        self.model = model or "gpt-4o-mini"
        self.provider = provider if complete is None else "custom"
        self._complete = complete
        self.name = f"llm:{self.provider}:{self.model} (unverified)"
        self.last_note: Optional[str] = None

    def supports(self, pack_id: str) -> bool:
        return True

    def available(self) -> bool:
        return self._complete is not None or llm_configured()

    def extract(self, text: str, profile: Optional[ClientProfile],
                specs: Mapping[str, Any]) -> List[ExtractedFact]:
        self.last_note = None
        if not self.available():
            self.last_note = ("not run: set OPENAI_API_KEY or a local OPENAI_BASE_URL and install "
                              "regulog-carveout[llm] to use the LLM extractor")
            return []
        if not text.strip():
            return []
        prompt = PROMPT.format(facts=_describe(specs), text=text)
        try:
            complete = self._complete or openai_complete(self.model)
            data = complete(prompt, schema_for(specs))
            if not isinstance(data, Mapping):
                raise ValueError("expected a JSON object")
            if data.get("refusal"):
                raise ValueError(f"refused: {data['refusal']}")
            if "facts" not in data or not isinstance(data["facts"], list):
                raise ValueError("missing or invalid facts list")
            for item in data["facts"]:
                if not isinstance(item, Mapping) or any(
                    not isinstance(item.get(key), str) for key in ("name", "value", "evidence")
                ):
                    raise ValueError("each fact must have string name, value and evidence fields")
        except Exception as exc:
            self.last_note = f"LLM reply unusable: {type(exc).__name__}: {exc}"
            return []
        haystack = _norm(text)
        out: List[ExtractedFact] = []
        dropped = 0
        for item in data["facts"]:
            name = str(item.get("name", ""))
            spec = specs.get(name)
            evidence = str(item.get("evidence", "")).strip()
            if spec is None or not evidence or _norm(evidence) not in haystack:
                dropped += 1
                continue
            value = _coerce(spec, item.get("value", ""))
            if value is None or not valid_value(spec, value):
                dropped += 1
                continue
            out.append(ExtractedFact(name, value, f'text: "{evidence}"', self.name))
        if dropped:
            self.last_note = (f"dropped {dropped} fact(s) without verbatim evidence or with an "
                              "invalid value")
        return out


__all__ = ["LLMFactExtractor", "llm_configured", "openai_complete", "schema_for"]
