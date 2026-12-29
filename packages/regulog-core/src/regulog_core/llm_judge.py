"""LLM-as-judge principle assessor.

Parallel to :class:`regulog_core.principle_engine.PrincipleAssessor` but uses
a chat model (via Ollama Cloud, OpenAI-compatible API, or any HTTP endpoint
that follows the same schema) to produce confidence scores.

The judge is prompted with: the principle text, the full exemplar set
(positive + negative per cluster), and the input text. It returns a
structured JSON object with the same shape as
:class:`PrincipleAssessment` so it slots into the eval harness identically.

For reproducibility, every prompt + raw response is persisted to disk so
reviewers can audit.
"""

from __future__ import annotations

import json
import math
import os
import re
import time
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Dict, List, Optional

from regulog_core.model_endpoint import local_endpoint, ollama_url, require_ollama_key
from regulog_core.types import (
    ClusterAssessment,
    Principle,
    PrincipleAssessment,
)


JUDGE_SYSTEM_PROMPT = """You are an expert UK financial regulation analyst evaluating cryptoasset financial promotions against the Financial Conduct Authority's principle-based regulations. You assess whether a promotion satisfies a regulatory principle by examining sub-concept clusters of evidence.

For each cluster, compare the input text to the positive exemplars (compliant behaviour) and negative exemplars (non-compliant behaviour). Assign a confidence score in [0.0, 1.0] where 1.0 means "strong evidence of compliance with this cluster's standard" and 0.0 means "strong evidence of non-compliance".

Be calibrated. Confidence 0.5 means evidence is genuinely mixed. Confidence 0.9 means you would defend this verdict in writing.

Respond ONLY with valid JSON matching the schema. Do not include explanatory prose outside the JSON object."""


JUDGE_USER_TEMPLATE = """PRINCIPLE: {principle_id}
TEXT: {principle_text}
ESCALATION_THRESHOLD: {threshold}

CLUSTERS:
{clusters_block}

PROMOTION_TEXT:
\"\"\"
{input_text}
\"\"\"

Return JSON exactly matching:
{{
  "per_cluster": [
    {{
      "cluster_id": "<id>",
      "confidence": <float in [0,1]>,
      "justification": "<one sentence>"
    }}
    // ... one entry per cluster ...
  ],
  "overall_confidence": <weighted average, float in [0,1]>,
  "escalate": <true if overall_confidence < threshold else false>,
  "reasoning": "<one paragraph summary>"
}}
"""


def _format_clusters_block(principle: Principle) -> str:
    blocks: List[str] = []
    for cluster in principle.clusters:
        pos = "\n".join(f"    + {e}" for e in cluster.positive_exemplars)
        neg = "\n".join(f"    - {e}" for e in cluster.negative_exemplars)
        blocks.append(
            f"- cluster_id: {cluster.cluster_id}\n"
            f"  name: {cluster.name}\n"
            f"  weight: {cluster.weight}\n"
            f"  positive_exemplars:\n{pos}\n"
            f"  negative_exemplars:\n{neg}"
        )
    return "\n".join(blocks)


def _extract_json(text: str) -> Dict[str, Any]:
    """Extract the first JSON object from a possibly noisy LLM response."""
    if not isinstance(text, str) or not text.strip():
        raise ValueError("no JSON: empty content")
    text = text.strip()
    # Fast path: response is already JSON.
    try:
        parsed = json.loads(text)
    except json.JSONDecodeError:
        pass
    else:
        if not isinstance(parsed, dict):
            raise ValueError("expected a JSON object")
        return parsed
    # Strip Markdown fences.
    fence = re.search(r"```(?:json)?\s*(\{.*?\})\s*```", text, re.DOTALL)
    if fence:
        return json.loads(fence.group(1))
    # Last resort: find the largest balanced { ... } block.
    depth = 0
    start = -1
    best: Optional[str] = None
    for i, ch in enumerate(text):
        if ch == "{":
            if depth == 0:
                start = i
            depth += 1
        elif ch == "}":
            depth -= 1
            if depth == 0 and start >= 0:
                candidate = text[start : i + 1]
                if best is None or len(candidate) > len(best):
                    best = candidate
    if best is not None:
        return json.loads(best)
    raise ValueError("no JSON object found in response")


@dataclass
class OllamaChatJudge:
    """Calls an Ollama chat endpoint (local or cloud) for the judge."""

    model_id: str = field(default_factory=lambda: os.environ.get("REGULOG_JUDGE_MODEL", ""))
    base_url: str = field(default_factory=lambda: os.environ.get("OLLAMA_HOST", "http://localhost:11434"))
    api_key: Optional[str] = field(default_factory=lambda: os.environ.get("OLLAMA_API_KEY"))
    temperature: float = 0.0
    seed: int = 42
    timeout: float = 180.0
    trace_dir: Optional[Path] = None

    num_predict: int = 1024

    def __post_init__(self) -> None:
        self.base_url = ollama_url(self.base_url)
        if not self.model_id or not self.model_id.strip():
            raise ValueError("Specify model_id or REGULOG_JUDGE_MODEL")
        require_ollama_key(self.base_url, self.api_key)
        if self.num_predict <= 0:
            raise ValueError("num_predict must be positive")
        if isinstance(self.trace_dir, str):
            self.trace_dir = Path(self.trace_dir)
        if self.trace_dir is not None:
            self.trace_dir.mkdir(parents=True, exist_ok=True)

    def _persist_trace(self, principle_id: str, prompt: Dict[str, Any], response: Dict[str, Any]) -> None:
        if self.trace_dir is None:
            return
        ts = int(time.time() * 1000)
        trace_path = self.trace_dir / f"{principle_id}_{ts}.json"
        trace_path.write_text(json.dumps({"model": self.model_id, "prompt": prompt, "response": response}, indent=2))

    def __call__(self, principle: Principle, input_text: str) -> Dict[str, Any]:
        import requests  # type: ignore[import-untyped]

        clusters_block = _format_clusters_block(principle)
        user = JUDGE_USER_TEMPLATE.format(
            principle_id=principle.principle_id,
            principle_text=principle.text,
            threshold=principle.escalation_threshold,
            clusters_block=clusters_block,
            input_text=input_text,
        )

        payload = {
            "model": self.model_id,
            "messages": [
                {"role": "system", "content": JUDGE_SYSTEM_PROMPT},
                {"role": "user", "content": user},
            ],
            "stream": False,
            "options": {"temperature": self.temperature, "seed": self.seed, "num_predict": self.num_predict},
            "format": "json",
        }
        headers = {"Content-Type": "application/json"}
        if self.api_key:
            headers["Authorization"] = f"Bearer {self.api_key}"

        with requests.Session() as session:
            if local_endpoint(self.base_url):
                session.trust_env = False
            response = session.post(
                f"{self.base_url.rstrip('/')}/api/chat",
                json=payload,
                headers=headers,
                timeout=self.timeout,
                allow_redirects=False,
            )
        if 300 <= response.status_code < 400:
            raise ValueError("unexpected judge redirect")
        response.raise_for_status()
        body = response.json()
        if not isinstance(body, dict) or not isinstance(body.get("message"), dict):
            raise ValueError("missing message in judge response")
        message = body["message"]
        if message.get("refusal"):
            raise ValueError(f"refused: {message['refusal']}")
        if body.get("done_reason") not in (None, "stop"):
            raise ValueError(f"incomplete response: {body['done_reason']}")
        content = message.get("content")
        parsed = _extract_json(content)
        self._persist_trace(principle.principle_id, payload, {"raw": body, "parsed": parsed})
        return parsed


class LLMJudgeAssessor:
    """Drop-in alternative to :class:`PrincipleAssessor` backed by a chat model."""

    def __init__(self, principles: List[Principle], judge: Optional[OllamaChatJudge] = None) -> None:
        self.principles = principles
        self.judge = judge or OllamaChatJudge()

    def assess(self, input_text: str) -> List[PrincipleAssessment]:
        if not input_text or not input_text.strip():
            return []
        return [self._assess_one(principle, input_text) for principle in self.principles]

    def _assess_one(self, principle: Principle, input_text: str) -> PrincipleAssessment:
        try:
            raw = self.judge(principle, input_text)
            return self._assessment_from_reply(principle, raw)
        except Exception as exc:
            # A failed model call is unknown, never evidence of compliance.
            # Keep this boundary per principle so the remaining checks still run.
            return PrincipleAssessment(
                principle_id=principle.principle_id,
                principle_text=principle.text,
                confidence_score=0.0,
                cluster_assessments=[],
                escalation_required=True,
                human_review_reason=f"judge reply unusable: {type(exc).__name__}: {exc}",
                regulation_id=principle.source,
            )

    @staticmethod
    def _confidence(value: Any, field_name: str) -> float:
        if (type(value) not in (int, float) or not math.isfinite(value)
                or not 0.0 <= value <= 1.0):
            raise ValueError(f"{field_name} must be a finite number in [0, 1]")
        return float(value)

    def _assessment_from_reply(self, principle: Principle, raw: Any) -> PrincipleAssessment:
        if not isinstance(raw, dict):
            raise ValueError("expected a JSON object")
        if raw.get("refusal"):
            raise ValueError(f"refused: {raw['refusal']}")
        if "overall_confidence" not in raw or "per_cluster" not in raw:
            raise ValueError("missing fields: overall_confidence and per_cluster are required")
        overall = self._confidence(raw["overall_confidence"], "overall_confidence")
        if "escalate" in raw and type(raw["escalate"]) is not bool:
            raise ValueError("escalate must be a boolean")
        if raw.get("reasoning") is not None and not isinstance(raw["reasoning"], str):
            raise ValueError("reasoning must be a string")
        if not isinstance(raw["per_cluster"], list):
            raise ValueError("per_cluster must be a list")
        per_cluster_payload = {}
        for item in raw["per_cluster"]:
            if not isinstance(item, dict) or not isinstance(item.get("cluster_id"), str):
                raise ValueError("each cluster must have a cluster_id")
            cluster_id = item["cluster_id"]
            if cluster_id in per_cluster_payload:
                raise ValueError(f"duplicate cluster: {cluster_id}")
            per_cluster_payload[cluster_id] = item
        if set(per_cluster_payload) != {c.cluster_id for c in principle.clusters}:
            raise ValueError("missing or unknown clusters")
        cluster_assessments: List[ClusterAssessment] = []
        for cluster in principle.clusters:
            payload = per_cluster_payload[cluster.cluster_id]
            cluster_assessments.append(
                ClusterAssessment(
                    cluster_id=cluster.cluster_id,
                    name=cluster.name,
                    confidence_score=self._confidence(payload.get("confidence"), cluster.cluster_id),
                    avg_positive_sim=float("nan"),
                    avg_negative_sim=float("nan"),
                    exemplars_matched=len(cluster.positive_exemplars) + len(cluster.negative_exemplars),
                )
            )
        escalate = raw.get("escalate", False) or overall < principle.escalation_threshold
        reason = None
        if escalate:
            reason = raw.get("reasoning") or (
                "judge requested human review" if raw.get("escalate")
                else f"confidence {overall:.3f} below threshold {principle.escalation_threshold:.3f}"
            )
        return PrincipleAssessment(
            principle_id=principle.principle_id,
            principle_text=principle.text,
            confidence_score=overall,
            cluster_assessments=cluster_assessments,
            escalation_required=escalate,
            human_review_reason=reason,
            regulation_id=principle.source,
        )


__all__ = ["LLMJudgeAssessor", "OllamaChatJudge", "JUDGE_SYSTEM_PROMPT", "JUDGE_USER_TEMPLATE"]
