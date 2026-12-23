"""Opt-in provider failure matrix; see CONTRIBUTING.md for server setup (#98)."""

import os
import re

import pytest

from regulog_core.llm_judge import LLMJudgeAssessor, OllamaChatJudge
from regulog_core.types import ExemplarCluster, JurisdictionType, Principle


URL = os.environ.get("REGULOG_SIMLLM_URL", "").rstrip("/")
pytestmark = [
    pytest.mark.integration,
    pytest.mark.skipif(not URL, reason="set REGULOG_SIMLLM_URL to opt in to the provider matrix"),
]


@pytest.mark.parametrize("threshold", [0.4, 0.6])
@pytest.mark.parametrize("model,case,reason", [
    ("fast", "judge-low", "Fictional terms need review"),
    ("fast", "judge-high", None),
    ("fast", "empty-json", "missing fields"),
    ("fast", "refusal", "refused|no JSON"),
    ("fast", "trailing-comma", "JSONDecodeError"),
    ("fast", "free-text", "no JSON"),
    ("fast", "string-false", "escalate must be a boolean"),
    ("fast", "empty-content", "empty content"),
    ("always-429", "provider", "429"),
    ("always-500", "provider", "500"),
    ("timeout", "provider", "504"),
    ("slow", "provider", "Timeout"),
])
def test_judge_provider_matrix(threshold, model, case, reason):
    pytest.importorskip("requests")
    principle = Principle(
        principle_id="FICTIONAL_FAIR", text="Communications must be clear, fair and not misleading",
        jurisdiction="ZZ", jurisdiction_type=JurisdictionType.PRINCIPLE_BASED,
        clusters=[ExemplarCluster("clarity", "Clarity", ["Clear terms"], ["Hidden terms"])],
        escalation_threshold=threshold,
    )
    judge = OllamaChatJudge(
        model_id=model, base_url=URL, api_key=None, timeout=0.05 if model == "slow" else 5,
    )
    assessment, = LLMJudgeAssessor([principle], judge=judge).assess(f"regulog-98:{case}")
    assert assessment.escalation_required is (reason is not None)
    if reason is not None:
        assert re.search(reason, assessment.human_review_reason)
    else:
        assert assessment.confidence_score == 0.9


@pytest.mark.asyncio
@pytest.mark.parametrize("model,case,error_name", [
    ("fast", "proof-ok", None),
    ("fast", "refusal", "ModelRefused"),
    ("fast", "empty-json", "ModelResponseError"),
    ("fast", "trailing-comma", "ModelResponseError"),
    ("fast", "free-text", "ModelResponseError"),
    ("fast", "empty-content", "ModelResponseError"),
    ("always-429", "provider", "RateLimitError"),
    ("always-500", "provider", "InternalServerError"),
    ("timeout", "provider", "InternalServerError"),
    ("slow", "provider", "APITimeoutError"),
])
async def test_proof_provider_matrix(model, case, error_name):
    sdk = pytest.importorskip("openai")
    llm = pytest.importorskip("regulog_llm")
    from regulog_runtime.proof_generator import ProofGenerationContext

    generator = llm.OpenAIProofGenerator(api_key="test", model=model, include_examples=False)
    generator.client.close()
    context = ProofGenerationContext(
        scenario={"product": f"regulog-98:{case}"}, regulations=[], client_profile={},
    )
    with sdk.OpenAI(
        api_key="test", base_url=f"{URL}/v1", max_retries=0,
        timeout=0.05 if model == "slow" else 5,
    ) as client:
        generator.client = client
        if error_name is None:
            proof = await generator.generate_proof(context)
            assert proof.datalog_code.rules == 'compliant("fixture").'
        else:
            error_type = getattr(llm, error_name, None) or getattr(sdk, error_name)
            with pytest.raises(error_type) as exc:
                await generator.generate_proof(context)
            if error_name == "ModelRefused":
                assert exc.value.refusal == "Cannot assess this fictional request"
