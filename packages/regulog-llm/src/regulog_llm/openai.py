"""OpenAI-based compliance proof generator.

Uses OpenAI's GPT-4 family to generate Datalog and Squirrel compliance
verification code from regulatory context. The concrete generator
satisfies the :class:`regulog_runtime.LLMProofGenerator` contract.

The ``openai`` Python SDK is an **optional** dependency — install
``regulog-llm[openai]`` to enable real API calls. The class will raise an
actionable :class:`ImportError` if instantiated without the SDK present.
"""

from __future__ import annotations

import logging
import os
import re
from typing import Any, Dict, List, Optional, Tuple

from regulog_core.model_endpoint import local_endpoint
from regulog_runtime.generated_code import (
    GeneratedComplianceProof,
    GeneratedDatalogCode,
    GeneratedSquirrelCode,
)
from regulog_runtime.proof_generator import LLMProofGenerator, ProofGenerationContext

from regulog_llm.prompts import CompliancePromptBuilder

try:
    import structlog

    logger = structlog.get_logger(__name__)
except ImportError:  # pragma: no cover - structlog is a hard dep, keep guard for safety
    logger = logging.getLogger(__name__)  # type: ignore[assignment]

# Lazy provider import — keeps the bare ``regulog-llm`` install free of the
# ``openai`` SDK. The class methods that actually need the SDK call
# :func:`_require_openai` to surface a clear install hint at call time.
try:
    import openai as _openai  # type: ignore[import-not-found]
except ImportError:  # pragma: no cover - exercised when extra not installed
    _openai = None  # type: ignore[assignment]


def _require_openai() -> Any:
    """Return the imported ``openai`` module or raise an actionable error."""
    if _openai is None:
        raise ImportError(
            "The 'openai' package is not installed. "
            "Install it with: pip install 'regulog-llm[openai]'"
        )
    return _openai


class ModelRefused(RuntimeError):
    """The provider declined the request; ``refusal`` contains its explanation."""

    def __init__(self, refusal: str) -> None:
        self.refusal = refusal
        super().__init__(f"Model refused: {refusal}")


class ModelResponseError(RuntimeError):
    """The model returned missing, incomplete or unparseable proof content."""


class OpenAIProofGenerator(LLMProofGenerator):
    """OpenAI GPT-4 based compliance proof generator.

    Uses GPT-4 to generate both Datalog rules and Squirrel code from
    regulatory context and client scenarios.

    Example::

        generator = OpenAIProofGenerator(model="gpt-4-turbo")

        context = ProofGenerationContext(
            scenario={"product": "cryptocurrency", "amount": 50000},
            regulations=[...],
            client_profile={...},
        )

        proof = await generator.generate_proof(context)

        # proof.datalog_code contains generated Datalog
        # proof.squirrel_code contains generated Squirrel
    """

    def __init__(
        self,
        api_key: Optional[str] = None,
        model: Optional[str] = None,
        temperature: float = 0.0,
        max_tokens: int = 4000,
        include_examples: bool = True,
    ):
        """Initialize OpenAI proof generator.

        Args:
            api_key: OpenAI API key (default: from ``OPENAI_API_KEY`` env var)
            model: Required for local endpoints. Hosted default: ``gpt-4-turbo-preview``.
            temperature: Generation temperature (default: 0.0 for determinism)
            max_tokens: Maximum tokens in response (default: 4000)
            include_examples: Include examples in prompts (default: True)
        """
        openai_module = _require_openai()

        self.api_key = api_key or os.getenv("OPENAI_API_KEY")
        base_url = os.getenv("OPENAI_BASE_URL", "")
        if not self.api_key and local_endpoint(base_url):
            self.api_key = "local-placeholder"
        if not self.api_key:
            raise ValueError(
                "OpenAI API key required. Set OPENAI_API_KEY environment variable "
                "or pass api_key parameter"
            )

        if local_endpoint(base_url) and not (model or "").strip():
            raise ValueError("Specify a local model for OpenAIProofGenerator")
        self.model = model or "gpt-4-turbo-preview"
        self.temperature = temperature
        self.max_tokens = max_tokens

        # Initialize OpenAI client
        if local_endpoint(base_url):
            import httpx

            self.client = openai_module.OpenAI(
                api_key=self.api_key, base_url=base_url,
                http_client=httpx.Client(trust_env=False, follow_redirects=False),
            )
        else:
            self.client = openai_module.OpenAI(api_key=self.api_key)

        # Prompt builder
        self.prompt_builder = CompliancePromptBuilder(include_examples=include_examples)

        # Track last generation
        self.last_prompt: Optional[str] = None
        self.last_response: Optional[str] = None
        self.last_token_usage: Optional[Dict[str, int]] = None

        logger.info(f"OpenAI generator initialized with model: {self.model}")

    async def generate_proof(
        self,
        context: ProofGenerationContext,
    ) -> GeneratedComplianceProof:
        """Generate Datalog + Squirrel proof from context.

        Args:
            context: Complete generation context

        Returns:
            :class:`GeneratedComplianceProof` with both Datalog and
            Squirrel code

        Raises:
            ModelRefused: If the model refuses, including its explanation.
            ModelResponseError: If the response is incomplete or cannot be parsed.
            Exception: Provider SDK errors propagate unchanged for caller retry policies.
        """
        # Build prompt
        prompt = self.prompt_builder.build_combined_prompt(context)
        self.last_prompt = prompt
        self.last_response = None
        self.last_token_usage = None

        logger.debug(f"Generated prompt ({len(prompt)} chars)")

        # Preserve provider exception types so callers can choose which to retry.
        response = self.client.chat.completions.create(
            model=self.model,
            messages=[
                {
                    "role": "system",
                    "content": "You are an expert at generating formal compliance verification code.",
                },
                {"role": "user", "content": prompt},
            ],
            temperature=self.temperature,
            max_tokens=self.max_tokens,
        )

        usage = getattr(response, "usage", None)
        if usage is not None:
            self.last_token_usage = {
                "prompt_tokens": usage.prompt_tokens,
                "completion_tokens": usage.completion_tokens,
                "total_tokens": usage.total_tokens,
            }
            logger.info(
                f"Generated proof: {usage.total_tokens} tokens "
                f"(prompt: {usage.prompt_tokens}, completion: {usage.completion_tokens})"
            )

        if not getattr(response, "choices", None):
            raise ModelResponseError("Model response has no choices")
        choice = response.choices[0]
        message = getattr(choice, "message", None)
        refusal = getattr(message, "refusal", None)
        if isinstance(refusal, str) and refusal.strip():
            raise ModelRefused(refusal)
        finish_reason = getattr(choice, "finish_reason", None)
        if finish_reason not in (None, "stop"):
            raise ModelResponseError(f"Incomplete model response: {finish_reason}")
        content = getattr(message, "content", None)
        self.last_response = content

        # Parse response
        try:
            datalog_code, squirrel_code = self._parse_response(content)
        except ValueError as e:
            logger.error(f"Failed to parse LLM response: {e}")
            logger.debug(f"Response content:\n{content}")
            raise ModelResponseError(f"Failed to parse generated code: {e}") from e

        # Create proof object
        proof = GeneratedComplianceProof(
            datalog_code=datalog_code,
            squirrel_code=squirrel_code,
            regulations_used=context.regulations,
            generation_prompt=prompt,
            llm_model=self.model,
        )

        return proof

    async def validate_generation(
        self,
        proof: GeneratedComplianceProof,
    ) -> bool:
        """Validate generated proof.

        Args:
            proof: Generated proof to validate

        Returns:
            True if valid, False otherwise
        """
        # Use built-in validation
        return proof.validate()

    def get_model_info(self) -> Dict[str, str]:
        """Get LLM model information."""
        return {
            "provider": "openai",
            "model": self.model,
            "temperature": str(self.temperature),
            "max_tokens": str(self.max_tokens),
        }

    def get_token_usage(self) -> Optional[Dict[str, int]]:
        """Get token usage from last generation."""
        return self.last_token_usage

    def _parse_response(
        self,
        content: Optional[str],
    ) -> Tuple[GeneratedDatalogCode, GeneratedSquirrelCode]:
        """Parse LLM response to extract Datalog and Squirrel code.

        Args:
            content: LLM response content

        Returns:
            Tuple of ``(GeneratedDatalogCode, GeneratedSquirrelCode)``

        Raises:
            ValueError: If parsing fails
        """
        if not isinstance(content, str) or not content.strip():
            raise ValueError("Empty or non-text model content")

        # Extract Datalog rules
        datalog_match = re.search(
            r"```datalog\s*\n(.*?)\n```",
            content,
            re.DOTALL,
        )

        if not datalog_match:
            # Try without language specifier
            datalog_match = re.search(
                r"## DATALOG RULES\s*\n```\s*\n(.*?)\n```",
                content,
                re.DOTALL,
            )

        if not datalog_match:
            raise ValueError("Could not find Datalog code block in response")

        datalog_rules = datalog_match.group(1).strip()

        # Extract Squirrel code
        squirrel_match = re.search(
            r"```squirrel\s*\n(.*?)\n```",
            content,
            re.DOTALL,
        )

        if not squirrel_match:
            # Try without language specifier
            squirrel_match = re.search(
                r"## SQUIRREL CODE\s*\n```\s*\n(.*?)\n```",
                content,
                re.DOTALL,
            )

        if not squirrel_match:
            raise ValueError("Could not find Squirrel code block in response")

        squirrel_code_text = squirrel_match.group(1).strip()
        if not datalog_rules or not squirrel_code_text:
            raise ValueError("Empty generated code block")

        # Extract metadata from response

        # Entry query for Datalog
        entry_query_match = re.search(
            r"\*\*Entry Query\*\*:\s*`([^`]+)`",
            content,
        )
        entry_query = entry_query_match.group(1).strip() if entry_query_match else ""

        # Violation predicates
        violation_preds_match = re.search(
            r"\*\*Violation Predicates\*\*:\s*`([^`]+)`",
            content,
        )
        violation_predicates: List[str] = []
        if violation_preds_match:
            preds_str = violation_preds_match.group(1).strip()
            violation_predicates = [p.strip() for p in preds_str.split(",")]

        # Entry function for Squirrel
        entry_func_match = re.search(
            r"\*\*Entry Function\*\*:\s*`([^`]+)`",
            content,
        )
        entry_function = entry_func_match.group(1).strip() if entry_func_match else "verify_compliance"

        # Arguments
        args_match = re.search(
            r"\*\*Arguments\*\*:\s*`([^`]+)`",
            content,
        )
        required_args: List[str] = []
        if args_match:
            args_str = args_match.group(1).strip()
            required_args = [a.strip() for a in args_str.split(",")]

        # If not found in metadata, try to extract from code
        if not entry_query:
            entry_query = self._extract_entry_query_from_datalog(datalog_rules)

        if not entry_function:
            entry_function = self._extract_function_name_from_squirrel(squirrel_code_text)

        if not required_args:
            required_args = self._extract_args_from_squirrel(squirrel_code_text, entry_function)

        # Create code objects
        datalog_code = GeneratedDatalogCode(
            rules=datalog_rules,
            entry_query=entry_query,
            violation_predicates=violation_predicates,
            metadata={},
        )

        squirrel_code = GeneratedSquirrelCode(
            code=squirrel_code_text,
            entry_function=entry_function,
            required_args=required_args,
            metadata={},
        )

        return datalog_code, squirrel_code

    def _extract_entry_query_from_datalog(self, rules: str) -> str:
        """Try to extract main query from Datalog rules."""
        # Look for common patterns like can_recommend, is_compliant, etc.
        patterns = [
            r"can_recommend\([^)]+\)",
            r"is_compliant\([^)]+\)",
            r"compliant\([^)]+\)",
        ]

        for pattern in patterns:
            match = re.search(pattern, rules)
            if match:
                return match.group(0)

        # Default fallback
        return "query_result()"

    def _extract_function_name_from_squirrel(self, code: str) -> str:
        """Extract function name from Squirrel code."""
        match = re.search(r"function\s+(\w+)\s*\(", code)
        if match:
            return match.group(1)
        return "verify_compliance"

    def _extract_args_from_squirrel(self, code: str, function_name: str) -> List[str]:
        """Extract function arguments from Squirrel code."""
        pattern = rf"function\s+{re.escape(function_name)}\s*\(([^)]*)\)"
        match = re.search(pattern, code)

        if match:
            args_str = match.group(1).strip()
            if args_str:
                return [arg.strip() for arg in args_str.split(",")]

        return []


__all__ = ["ModelRefused", "ModelResponseError", "OpenAIProofGenerator"]
