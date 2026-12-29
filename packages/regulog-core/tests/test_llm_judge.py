"""Offline failure matrix for the model-backed principle control (#98)."""

import json
import sys
from dataclasses import replace
from types import SimpleNamespace
from unittest.mock import Mock

import pytest

from regulog_core.llm_judge import LLMJudgeAssessor, OllamaChatJudge
from regulog_core.types import ExemplarCluster, JurisdictionType, Principle


def make_principle(threshold=0.6):
    return Principle(
        principle_id="FICTIONAL_FAIR",
        text="Communications must be clear, fair and not misleading",
        jurisdiction="ZZ",
        jurisdiction_type=JurisdictionType.PRINCIPLE_BASED,
        clusters=[ExemplarCluster(
            cluster_id="clarity", name="Clarity",
            positive_exemplars=["Clear terms"], negative_exemplars=["Hidden terms"],
        )],
        escalation_threshold=threshold,
        source="FICTIONAL_RULE",
    )


def valid_reply(confidence=0.2, escalate=True):
    return {
        "overall_confidence": confidence,
        "per_cluster": [{"cluster_id": "clarity", "confidence": confidence}],
        "escalate": escalate,
        "reasoning": "Fictional model assessment",
    }


@pytest.mark.parametrize("threshold", [0.0, 0.4, 0.5, 0.6])
@pytest.mark.parametrize("body,error,reason", [
    ({"message": {"content": json.dumps(valid_reply())}}, None, "Fictional"),
    ({"message": {"content": "{}"}}, None, "missing fields"),
    ({"message": {"content": None, "refusal": "Cannot assess this request"}},
     None, "refused: Cannot assess this request"),
    ({"message": {"content": '{"overall_confidence": 0.2, "escalate": true,}'}},
     None, "JSONDecodeError"),
    ({"message": {"content": "I cannot assess this request"}}, None, "no JSON"),
    (None, RuntimeError("HTTP 429"), "HTTP 429"),
    (None, RuntimeError("HTTP 500"), "HTTP 500"),
    (None, TimeoutError("provider timed out"), "TimeoutError"),
    (None, ConnectionError("connection aborted"), "ConnectionError"),
    ({"message": {"content": json.dumps(valid_reply(0.9, "false"))}},
     None, "escalate must be a boolean"),
    ({"message": {"content": None}}, None, "empty content"),
    ({"message": {"content": ""}}, None, "empty content"),
    ({"message": {"content": "[]"}}, None, "JSON object"),
    ({}, None, "missing message"),
    ([], None, "missing message"),
    ({"message": {"content": json.dumps(valid_reply(0.9, False))}, "done_reason": "length"},
     None, "incomplete response"),
], ids=["valid", "empty-json", "refusal", "trailing-comma", "free-text", "429", "500",
        "timeout", "abort", "string-false", "null-content", "empty-content", "array",
        "missing-message", "invalid-envelope", "truncated"])
def test_judge_failure_matrix(monkeypatch, threshold, body, error, reason):
    response = Mock(status_code=200)
    response.json.return_value = body
    response.raise_for_status.side_effect = error
    post = Mock(return_value=response)
    if isinstance(error, (TimeoutError, ConnectionError)):
        post.side_effect = error
    from contextlib import nullcontext

    session = SimpleNamespace(post=post)
    monkeypatch.setitem(sys.modules, "requests", SimpleNamespace(Session=lambda: nullcontext(session)))

    assessment, = LLMJudgeAssessor(
        [make_principle(threshold)], judge=OllamaChatJudge(model_id="fixture", api_key=None),
    ).assess("A fictional promotion")

    assert assessment.escalation_required is True
    assert reason in assessment.human_review_reason
    assert assessment.regulation_id == "FICTIONAL_RULE"
    if reason == "Fictional":
        assert assessment.confidence_score == 0.2
        assert len(assessment.cluster_assessments) == 1
    else:
        assert assessment.confidence_score == 0.0
        assert assessment.cluster_assessments == []
        assert assessment.human_review_reason.startswith("judge reply unusable:")


@pytest.mark.parametrize("field,value", [
    ("overall_confidence", None), ("overall_confidence", "0.9"),
    ("overall_confidence", True), ("overall_confidence", float("nan")),
    ("overall_confidence", float("inf")), ("overall_confidence", -0.1),
    ("overall_confidence", 1.1), ("per_cluster", None), ("per_cluster", {}),
    ("per_cluster", []), ("per_cluster", [None]),
    ("per_cluster", [{"cluster_id": "clarity"}]),
    ("per_cluster", [{"cluster_id": "unknown", "confidence": 0.9}]),
    ("per_cluster", [{"cluster_id": "clarity", "confidence": 0.9}] * 2),
    ("escalate", "true"), ("escalate", 0), ("escalate", 1), ("escalate", None),
    ("reasoning", []),
])
def test_invalid_fields_never_pass(field, value):
    reply = valid_reply(0.9, False)
    reply[field] = value
    assessment, = LLMJudgeAssessor(
        [make_principle(0.0)], judge=Mock(return_value=reply),
    ).assess("A fictional promotion")
    assert assessment.escalation_required is True
    assert assessment.human_review_reason.startswith("judge reply unusable:")


@pytest.mark.parametrize("value", [None, True, "0.9", -0.1, 1.1, float("nan"), float("inf")])
def test_invalid_cluster_confidence_never_passes(value):
    reply = valid_reply(0.9, False)
    reply["per_cluster"][0]["confidence"] = value
    assessment, = LLMJudgeAssessor(
        [make_principle(0.0)], judge=Mock(return_value=reply),
    ).assess("A fictional promotion")
    assert assessment.escalation_required is True
    assert "clarity must be a finite number" in assessment.human_review_reason


@pytest.mark.parametrize("reply", [None, [], {}, {"overall_confidence": 0.9},
                                   {"per_cluster": []}, {"refusal": "Cannot assess"}])
def test_invalid_reply_does_not_stop_other_principles(reply):
    principles = [make_principle(), replace(make_principle(), principle_id="SECOND")]
    judge = Mock(side_effect=[reply, valid_reply(0.9, False)])
    results = LLMJudgeAssessor(principles, judge=judge).assess("A fictional promotion")
    assert [a.principle_id for a in results] == ["FICTIONAL_FAIR", "SECOND"]
    assert [a.escalation_required for a in results] == [True, False]
    assert results[1].confidence_score == 0.9
    assert results[1].human_review_reason is None
    assert judge.call_count == 2


def test_provider_failure_does_not_stop_other_principles():
    judge = Mock(side_effect=[TimeoutError("provider timed out"), valid_reply(0.9, False)])
    results = LLMJudgeAssessor([make_principle(), make_principle()], judge=judge).assess(
        "A fictional promotion")
    assert [a.escalation_required for a in results] == [True, False]
    assert "TimeoutError" in results[0].human_review_reason


@pytest.mark.parametrize("include_flag", [True, False])
def test_threshold_is_enforced_with_a_false_or_missing_flag(include_flag):
    reply = valid_reply(0.2, False)
    reply.pop("reasoning")
    if not include_flag:
        reply.pop("escalate")
    assessment, = LLMJudgeAssessor(
        [make_principle()], judge=Mock(return_value=reply),
    ).assess("A fictional promotion")
    assert assessment.escalation_required is True
    assert "below threshold" in assessment.human_review_reason


@pytest.mark.parametrize("content", ["", " "])
def test_empty_input_does_not_call_provider(content):
    judge = Mock()
    assert LLMJudgeAssessor([make_principle()], judge=judge).assess(content) == []
    judge.assert_not_called()
