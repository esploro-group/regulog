"""Unit tests for the OpenAI proof generator.

The ``openai`` SDK is an optional extra; tests that exercise the
generator are gated by :func:`pytest.importorskip` so the suite still
passes when the extra is not installed.
"""

from __future__ import annotations

from types import SimpleNamespace
from unittest.mock import MagicMock, patch

import pytest

from regulog_runtime.generated_code import GeneratedComplianceProof
from regulog_runtime.proof_generator import ProofGenerationContext

from regulog_llm import ModelRefused, ModelResponseError, OpenAIProofGenerator


_FAKE_OPENAI_RESPONSE_CONTENT = """## DATALOG RULES

```datalog
product_risk_level("cryptocurrency", "very_high").
target_market_knowledge("cryptocurrency", 4).

inadequate_knowledge(Client, Product) :-
    client_knowledge_score(Client, Product, Score),
    target_market_knowledge(Product, Required),
    Score < Required.

fca_violation(Client, "COBS_10_2_1R_knowledge", Product) :-
    inadequate_knowledge(Client, Product).

can_recommend(Firm, Client, Product, Amount) :-
    recommendation(Firm, Client, Product, Amount),
    !fca_violation(Client, _, Product).
```

**Entry Query**: `can_recommend("FIRM_A", "C1", "cryptocurrency", 50000)`

**Violation Predicates**: `fca_violation`

## SQUIRREL CODE

```squirrel
function verify_compliance(client_id, product, amount) {
    print("=== FCA COMPLIANCE VERIFICATION ===");
    local violations = [];
    if (1 < 4) {
        violations.append({regulation: "COBS_10_2_1R"});
    }
    return {compliant: violations.len() == 0, violations: violations};
}
```

**Entry Function**: `verify_compliance`

**Arguments**: `client_id, product, amount`
"""


@pytest.fixture
def failure_generator():
    fake_openai, completions = _build_fake_openai_module()
    with patch("regulog_llm.openai._openai", fake_openai):
        yield OpenAIProofGenerator(api_key="test", include_examples=False), completions


@pytest.fixture
def failure_context():
    return ProofGenerationContext(
        scenario={"product": "Fictional promotion"}, regulations=[], client_profile={},
    )


def _build_fake_openai_module():
    """Construct a minimal fake of the ``openai`` SDK surface we use."""
    fake_response = SimpleNamespace(
        choices=[
            SimpleNamespace(
                message=SimpleNamespace(content=_FAKE_OPENAI_RESPONSE_CONTENT),
            )
        ],
        usage=SimpleNamespace(prompt_tokens=120, completion_tokens=300, total_tokens=420),
    )

    fake_completions = MagicMock()
    fake_completions.create = MagicMock(return_value=fake_response)

    fake_client = MagicMock()
    fake_client.chat = SimpleNamespace(completions=fake_completions)

    fake_openai = MagicMock()
    fake_openai.OpenAI = MagicMock(return_value=fake_client)
    return fake_openai, fake_completions


@pytest.mark.asyncio
@pytest.mark.parametrize("content", [None, _FAKE_OPENAI_RESPONSE_CONTENT])
async def test_refusal_keeps_text_even_with_content(failure_generator, failure_context, content):
    generator, completions = failure_generator
    completions.create.return_value.choices[0].message = SimpleNamespace(
        content=content, refusal="I cannot generate this proof",
    )
    with pytest.raises(ModelRefused, match="I cannot generate this proof") as exc:
        await generator.generate_proof(failure_context)
    assert exc.value.refusal == "I cannot generate this proof"


@pytest.mark.asyncio
@pytest.mark.parametrize("content", [None, "", "  ", "{}", '{"answer": true,}', "No code", []])
async def test_unusable_content_has_distinct_error(failure_generator, failure_context, content):
    generator, completions = failure_generator
    completions.create.return_value.choices[0].message.content = content
    with pytest.raises(ModelResponseError) as exc:
        await generator.generate_proof(failure_context)
    assert isinstance(exc.value.__cause__, ValueError)


@pytest.mark.asyncio
@pytest.mark.parametrize("kind", ["missing-choices", "missing-message", "length", "content_filter"])
async def test_incomplete_responses_stop_generation(failure_generator, failure_context, kind):
    generator, completions = failure_generator
    response = completions.create.return_value
    if kind == "missing-choices":
        response.choices = []
    elif kind == "missing-message":
        response.choices[0].message = None
    else:
        response.choices[0].finish_reason = kind
    with pytest.raises(ModelResponseError):
        await generator.generate_proof(failure_context)


@pytest.mark.asyncio
@pytest.mark.parametrize("missing_attribute", [True, False])
async def test_absent_usage_is_valid_and_clears_old_usage(
    failure_generator, failure_context, missing_attribute,
):
    generator, completions = failure_generator
    await generator.generate_proof(failure_context)
    assert generator.get_token_usage()["total_tokens"] == 420
    if missing_attribute:
        del completions.create.return_value.usage
    else:
        completions.create.return_value.usage = None
    proof = await generator.generate_proof(failure_context)
    assert proof.validate() is True
    assert generator.get_token_usage() is None


@pytest.mark.asyncio
@pytest.mark.parametrize("kind", ["429", "500", "timeout", "connection"])
async def test_provider_errors_keep_their_type_and_instance(
    failure_generator, failure_context, kind,
):
    sdk = pytest.importorskip("openai")
    httpx = pytest.importorskip("httpx")
    request = httpx.Request("POST", "http://provider.invalid/v1/chat/completions")
    if kind == "timeout":
        error = sdk.APITimeoutError(request=request)
    elif kind == "connection":
        error = sdk.APIConnectionError(request=request)
    else:
        error_type = sdk.RateLimitError if kind == "429" else sdk.InternalServerError
        error = error_type(
            "synthetic provider failure",
            response=httpx.Response(int(kind), request=request), body=None,
        )
    generator, completions = failure_generator
    await generator.generate_proof(failure_context)
    completions.create.side_effect = error
    with pytest.raises(type(error)) as exc:
        await generator.generate_proof(failure_context)
    assert exc.value is error
    assert generator.last_response is None
    assert generator.get_token_usage() is None


class TestOpenAIProofGeneratorRequiresExtra:
    """Sanity: importing the module is always safe; instantiation needs the extra."""

    def test_module_importable_without_extra(self):
        """Importing :mod:`regulog_llm.openai` never fails on a bare install."""
        from regulog_llm import openai as regulog_openai_module  # noqa: F401

        assert hasattr(regulog_openai_module, "OpenAIProofGenerator")


class TestOpenAIProofGenerator:
    """SDK-gated round-trip tests."""

    def test_init_requires_api_key(self):
        """Without an API key the generator raises ``ValueError``."""
        pytest.importorskip("openai")

        fake_openai, _ = _build_fake_openai_module()
        with patch("regulog_llm.openai._openai", fake_openai):
            with patch.dict("os.environ", {}, clear=True):
                with pytest.raises(ValueError, match="API key required"):
                    from regulog_llm.openai import OpenAIProofGenerator

                    OpenAIProofGenerator(api_key=None)

    def test_init_with_explicit_key(self):
        """Constructor accepts an explicit key and instantiates the client."""
        pytest.importorskip("openai")

        fake_openai, _ = _build_fake_openai_module()
        with patch("regulog_llm.openai._openai", fake_openai):
            from regulog_llm.openai import OpenAIProofGenerator

            generator = OpenAIProofGenerator(api_key="sk-test", model="gpt-4o")
            assert generator.api_key == "sk-test"
            assert generator.model == "gpt-4o"
            fake_openai.OpenAI.assert_called_once_with(api_key="sk-test")

    @pytest.mark.asyncio
    async def test_generate_proof_round_trip(self):
        """``generate_proof`` parses the canned response into a full proof."""
        pytest.importorskip("openai")

        fake_openai, fake_completions = _build_fake_openai_module()
        with patch("regulog_llm.openai._openai", fake_openai):
            from regulog_llm.openai import OpenAIProofGenerator

            generator = OpenAIProofGenerator(api_key="sk-test", include_examples=False)

            context = ProofGenerationContext(
                scenario={"product": "cryptocurrency", "amount": 50000},
                regulations=[
                    {"id": "COBS_10_2_1R", "text": "Appropriateness rule", "relevance": 0.9},
                ],
                client_profile={"client_id": "C1", "knowledge_scores": {"cryptocurrency": 2}},
            )

            proof = await generator.generate_proof(context)

        assert isinstance(proof, GeneratedComplianceProof)
        assert proof.llm_model == generator.model
        assert "can_recommend" in proof.datalog_code.rules
        assert proof.datalog_code.entry_query.startswith("can_recommend")
        assert proof.squirrel_code.entry_function == "verify_compliance"
        assert proof.squirrel_code.required_args == ["client_id", "product", "amount"]
        assert proof.validate() is True
        assert generator.last_token_usage == {
            "prompt_tokens": 120,
            "completion_tokens": 300,
            "total_tokens": 420,
        }

        # The mocked OpenAI client should have been invoked once with our prompt.
        fake_completions.create.assert_called_once()
        kwargs = fake_completions.create.call_args.kwargs
        assert kwargs["model"] == generator.model
        assert kwargs["temperature"] == generator.temperature
        assert kwargs["max_tokens"] == generator.max_tokens
        assert kwargs["messages"][0]["role"] == "system"
        assert kwargs["messages"][1]["role"] == "user"

    def test_get_model_info(self):
        pytest.importorskip("openai")

        fake_openai, _ = _build_fake_openai_module()
        with patch("regulog_llm.openai._openai", fake_openai):
            from regulog_llm.openai import OpenAIProofGenerator

            generator = OpenAIProofGenerator(api_key="sk-test", model="gpt-4-turbo")

        info = generator.get_model_info()
        assert info["provider"] == "openai"
        assert info["model"] == "gpt-4-turbo"
