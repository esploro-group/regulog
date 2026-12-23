"""LLM proof-generation tests.

The concrete OpenAI generator lives in the ``regulog-llm`` distribution
(Phase 3 wave). Until it exists, the heavy tests skip via
``pytest.importorskip`` while the lightweight surface tests still run
against the ABCs declared in :mod:`regulog_runtime.proof_generator`.
"""

from __future__ import annotations

import os

import pytest

from regulog_runtime.generated_code import GeneratedComplianceProof
from regulog_runtime.proof_generator import ProofGenerationContext


# ---------------------------------------------------------------------------
# Pure-runtime smoke tests (no regulog-llm needed)
# ---------------------------------------------------------------------------


class TestProofGenerationContext:
    """Lightweight tests for the pure-data ``ProofGenerationContext`` shape."""

    @pytest.fixture
    def context(self):
        return ProofGenerationContext(
            scenario={"product": "cryptocurrency", "amount": 50000},
            regulations=[
                {
                    "id": "COBS_9_2_1R",
                    "text": "A firm must ensure suitability...",
                    "relevance": 0.95,
                }
            ],
            client_profile={
                "client_id": "CLIENT_001",
                "client_type": "retail",
                "knowledge_scores": {"cryptocurrency": 2},
                "financial_situation": {
                    "liquid_assets": 65000,
                    "annual_income": 45000,
                },
                "risk_tolerance": "moderate",
            },
        )

    def test_regulation_helpers(self, context):
        assert context.get_regulation_ids() == ["COBS_9_2_1R"]
        assert context.get_regulation_texts() == ["A firm must ensure suitability..."]

    def test_to_prompt_dict(self, context):
        prompt_dict = context.to_prompt_dict()

        assert prompt_dict["scenario"]["product"] == "cryptocurrency"
        assert prompt_dict["client_profile"]["client_id"] == "CLIENT_001"
        assert prompt_dict["additional_context"] == {}


# ---------------------------------------------------------------------------
# Concrete-generator tests (require regulog-llm; auto-skipped until it lands)
# ---------------------------------------------------------------------------

regulog_llm = pytest.importorskip(
    "regulog_llm",
    reason="regulog-llm distribution not yet built (Phase 3 wave)",
)


class TestPromptBuilder:
    """Tests for the prompt builder shipped by ``regulog-llm``."""

    @pytest.fixture
    def context(self):
        return ProofGenerationContext(
            scenario={"product": "cryptocurrency", "amount": 50000},
            regulations=[
                {
                    "id": "COBS_9_2_1R",
                    "text": "A firm must ensure suitability...",
                    "relevance": 0.95,
                }
            ],
            client_profile={
                "client_id": "CLIENT_001",
                "client_type": "retail",
                "knowledge_scores": {"cryptocurrency": 2},
                "financial_situation": {
                    "liquid_assets": 65000,
                    "annual_income": 45000,
                },
                "risk_tolerance": "moderate",
            },
        )

    def test_build_combined_prompt(self, context):
        from regulog_llm import CompliancePromptBuilder

        builder = CompliancePromptBuilder()
        prompt = builder.build_combined_prompt(context)

        assert len(prompt) > 0
        assert "regulog" in prompt
        assert "Datalog" in prompt
        assert "Squirrel" in prompt

    def test_prompt_includes_regulations(self, context):
        from regulog_llm import CompliancePromptBuilder

        builder = CompliancePromptBuilder()
        prompt = builder.build_combined_prompt(context)

        assert "COBS_9_2_1R" in prompt
        assert "suitability" in prompt

    def test_prompt_includes_scenario(self, context):
        from regulog_llm import CompliancePromptBuilder

        builder = CompliancePromptBuilder()
        prompt = builder.build_combined_prompt(context)

        assert "cryptocurrency" in prompt
        assert "50000" in prompt or "50,000" in prompt

    def test_prompt_includes_client_profile(self, context):
        from regulog_llm import CompliancePromptBuilder

        builder = CompliancePromptBuilder()
        prompt = builder.build_combined_prompt(context)

        assert "CLIENT_001" in prompt
        assert "retail" in prompt
        assert "65000" in prompt or "65,000" in prompt


class TestOpenAIGenerator:
    """OpenAI generator tests (skipped until regulog-llm.openai is shipped)."""

    @pytest.fixture(autouse=True)
    def _require_openai_module(self):
        pytest.importorskip(
            "regulog_llm.openai",
            reason="regulog_llm.openai not yet available",
        )
        pytest.importorskip("openai", reason="openai SDK not installed")

    def test_initialization_with_api_key(self):
        from unittest.mock import Mock, patch

        with patch("regulog_llm.openai._openai") as mock_openai:
            mock_openai.OpenAI = Mock()

            from regulog_llm.openai import OpenAIProofGenerator

            generator = OpenAIProofGenerator(api_key="test_key")

            assert generator.api_key == "test_key"
            mock_openai.OpenAI.assert_called_once_with(api_key="test_key")

    @pytest.mark.asyncio
    async def test_generate_proof_returns_compliance_proof(self):
        """Smoke test: a mocked client roundtrips through ``generate_proof``."""
        from unittest.mock import Mock, patch

        with patch("regulog_llm.openai._openai") as mock_openai:
            mock_client = Mock()
            mock_openai.OpenAI = Mock(return_value=mock_client)

            mock_response = Mock()
            mock_response.choices = [Mock(finish_reason="stop")]
            mock_response.choices[0].message.refusal = None
            mock_response.choices[0].message.content = """
## DATALOG RULES

```datalog
violation(C, "test") :- inadequate(C).
can_recommend(F, C, P, A) :- !violation(C, _).
```

**Entry Query**: `can_recommend("F", "C", "P", 1000)`
**Violation Predicates**: `violation`

## SQUIRREL CODE

```squirrel
function verify_compliance(client_id, product, amount) {
    print("Checking compliance");
    return {compliant: true, violations: []};
}
```

**Entry Function**: `verify_compliance`
**Arguments**: `client_id, product, amount`
"""
            mock_response.usage = Mock(
                prompt_tokens=1000,
                completion_tokens=500,
                total_tokens=1500,
            )

            mock_client.chat.completions.create = Mock(return_value=mock_response)

            from regulog_llm.openai import OpenAIProofGenerator

            generator = OpenAIProofGenerator(api_key="test")
            ctx = ProofGenerationContext(
                scenario={"product": "test", "amount": 1000},
                regulations=[{"id": "TEST", "text": "Test regulation"}],
                client_profile={"client_id": "C1"},
            )

            proof = await generator.generate_proof(ctx)
            assert isinstance(proof, GeneratedComplianceProof)


# Integration test: real OpenAI key (only when set)


@pytest.mark.integration
@pytest.mark.skipif(
    not os.getenv("OPENAI_API_KEY"),
    reason="OPENAI_API_KEY not set",
)
class TestOpenAIIntegration:
    @pytest.mark.asyncio
    async def test_real_generation(self):
        pytest.importorskip("regulog_llm.openai")
        from regulog_llm.openai import OpenAIProofGenerator

        generator = OpenAIProofGenerator()

        ctx = ProofGenerationContext(
            scenario={"product": "cryptocurrency", "amount": 50000},
            regulations=[
                {
                    "id": "COBS_10_2_1R",
                    "text": "A firm must assess client knowledge for complex instruments",
                    "relevance": 0.9,
                }
            ],
            client_profile={
                "client_id": "CLIENT_001",
                "knowledge_scores": {"cryptocurrency": 2},
            },
        )

        proof = await generator.generate_proof(ctx)
        assert proof.datalog_code.rules != ""
        assert proof.squirrel_code.code != ""
        assert proof.validate()
