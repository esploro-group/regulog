"""regulog LLM provider adapters and prompt builders.

The ``regulog-llm`` distribution ships concrete LLM-side components that
plug into the verification kernel:

* :class:`regulog_llm.openai.OpenAIProofGenerator` — GPT-4 / GPT-4-turbo
  driven dual-engine (Datalog + Squirrel) proof generation that satisfies
  the :class:`regulog_runtime.LLMProofGenerator` contract.
* :class:`regulog_llm.ollama.OllamaAdapter`,
  :class:`regulog_llm.ollama.OllamaMessage` — Local and hosted Ollama chat + tool
  calling with an opt-in mock mode for demos.
* :class:`regulog_llm.prompts.CompliancePromptBuilder` — structured prompt
  templates for dual-engine compliance code generation.

Provider SDKs (``openai``, ``ollama``) are optional extras and are
imported lazily inside the adapter classes — the base distribution has
no compile-time dependency on a provider package, so::

    pip install regulog-llm

works without dragging either SDK in. Install ``regulog-llm[openai]`` or
``regulog-llm[ollama]`` to enable the corresponding adapter.
"""

from __future__ import annotations

__version__ = "0.3.0"

from regulog_llm.ollama import OllamaAdapter, OllamaMessage
from regulog_llm.openai import ModelRefused, ModelResponseError, OpenAIProofGenerator
from regulog_llm.prompts import CompliancePromptBuilder

__all__ = [
    "__version__",
    "OpenAIProofGenerator",
    "ModelRefused",
    "ModelResponseError",
    "CompliancePromptBuilder",
    "OllamaAdapter",
    "OllamaMessage",
]
