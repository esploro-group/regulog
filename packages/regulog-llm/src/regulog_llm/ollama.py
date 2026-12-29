"""Ollama adapter for regulog.

Provides a unified interface to local and hosted Ollama for LLM
inference, supporting both real API calls and mock/cached responses for
demo purposes.

Environment variables:
    OLLAMA_API_KEY: API key for Ollama (Bearer token).
    OLLAMA_MODEL: Model to use (default: ``llama3.3:latest``).
    OLLAMA_HOST: Server URL (key-only configurations retain ollama.com).

Usage::

    adapter = OllamaAdapter()
    response = await adapter.chat(
        messages=[{"role": "user", "content": "Hello"}],
        tools=[...],
    )

The ``ollama`` Python SDK is an **optional** dependency — install
``regulog-llm[ollama]`` to enable real API calls. Without it the adapter
can still run in explicit mock mode.
"""

from __future__ import annotations

import json
import logging
import os
from dataclasses import dataclass
from typing import Any, Dict, List, Optional
from urllib.parse import urlsplit

from regulog_core.model_endpoint import local_endpoint, ollama_url, require_ollama_key

# Lazy provider import — matches the optional-extra pattern used by
# regulog-search for ``zvec``. Importing the SDK at module scope is fine,
# but we keep the failure soft so the bare ``regulog-llm`` install still
# imports cleanly.
try:
    import ollama as _ollama
except ImportError:  # pragma: no cover - exercised when extra not installed
    _ollama = None  # type: ignore[assignment]

logger = logging.getLogger(__name__)


def _require_ollama() -> Any:
    """Return the imported ``ollama`` module or raise an actionable error."""
    if _ollama is None:
        raise ImportError(
            "The 'ollama' package is not installed. "
            "Install it with: pip install 'regulog-llm[ollama]'"
        )
    return _ollama


@dataclass
class OllamaMessage:
    """Normalized message from Ollama."""

    role: str
    content: Optional[str] = None
    tool_calls: Optional[List[Dict[str, Any]]] = None


class OllamaAdapter:
    """Adapter for Ollama LLM inference.

    Supports:

    - Chat completion with message history
    - Tool calling (function calling)
    - Streaming and non-streaming modes
    - Mock mode for demos without an API key
    """

    def __init__(
        self,
        api_key: Optional[str] = None,
        model: Optional[str] = None,
        host: Optional[str] = None,
        mock_mode: Optional[bool] = None,
    ):
        self.api_key = api_key or os.getenv("OLLAMA_API_KEY")
        self.model = model or os.getenv("OLLAMA_MODEL", "llama3.3:latest")
        # Preserve the destination for existing key-only hosted users.
        default = "https://ollama.com" if self.api_key else "http://localhost:11434"
        self.host = ollama_url(host or os.getenv("OLLAMA_HOST") or default)
        parts = urlsplit(self.host)
        if mock_mode is None:
            setting = os.getenv("REGULOG_LLM_MOCK", "").strip().lower()
            if setting in ("1", "true", "yes"):
                mock_mode = True
            elif setting in ("0", "false", "no"):
                mock_mode = False
            elif setting:
                raise ValueError("Set REGULOG_LLM_MOCK to 0 or 1")
            else:
                mock_mode = False
        if not mock_mode:
            require_ollama_key(self.host, self.api_key)
        self.mock_mode = mock_mode

        self._client: Optional[Any] = None
        if not self.mock_mode and _ollama is not None:
            headers = {}
            if self.api_key:
                headers["Authorization"] = f"Bearer {self.api_key}"
            kwargs = {"trust_env": False, "follow_redirects": False} if local_endpoint(self.host) else {}
            self._client = _ollama.Client(host=self.host, headers=headers, **kwargs)
            logger.info("Ollama client initialized: %s", parts.netloc)
        elif self.mock_mode:
            logger.warning("Ollama adapter running in MOCK mode")
        else:
            logger.warning(
                "Ollama client not available (ollama package not installed). "
                "Install with: pip install 'regulog-llm[ollama]'"
            )

    def is_available(self) -> bool:
        """Check if the adapter can make real API calls."""
        return self._client is not None and not self.mock_mode

    async def chat(
        self,
        messages: List[Dict[str, str]],
        tools: Optional[List[Dict[str, Any]]] = None,
        stream: bool = False,
        options: Optional[Dict[str, Any]] = None,
    ) -> OllamaMessage:
        """Send a chat request to Ollama.

        Args:
            messages: List of messages in OpenAI format.
            tools: Optional list of tool definitions.
            stream: Whether to stream the response.
            options: Additional Ollama options (temperature, num_ctx, etc.).

        Returns:
            Normalized :class:`OllamaMessage` with content and optional
            ``tool_calls``.
        """
        if self.mock_mode:
            return self._mock_chat(messages, tools)

        if not self._client:
            # Surface the install hint at call-time, not construction time.
            _require_ollama()
            raise RuntimeError(
                "Ollama client not available. Install ollama package or enable mock_mode."
            )

        kwargs: Dict[str, Any] = {
            "model": self.model,
            "messages": messages,
            "stream": stream,
        }

        if tools:
            kwargs["tools"] = tools

        if options:
            kwargs["options"] = options

        try:
            response = self._client.chat(**kwargs)
        except Exception as e:
            logger.error(f"Ollama chat failed: {e}")
            raise

        if stream:
            # For streaming, accumulate chunks and return final message
            return await self._handle_streaming(response)

        # Non-streaming response
        message = response.get("message", {})
        return OllamaMessage(
            role=message.get("role", "assistant"),
            content=message.get("content"),
            tool_calls=message.get("tool_calls"),
        )

    async def _handle_streaming(self, response: Any) -> OllamaMessage:
        """Accumulate streaming chunks into a single message."""
        content_parts: List[str] = []
        tool_calls: List[Dict[str, Any]] = []
        role = "assistant"

        for chunk in response:
            msg = chunk.get("message", {})
            if msg.get("role"):
                role = msg["role"]
            if msg.get("content"):
                content_parts.append(msg["content"])
            if msg.get("tool_calls"):
                tool_calls.extend(msg["tool_calls"])

        return OllamaMessage(
            role=role,
            content="".join(content_parts) if content_parts else None,
            tool_calls=tool_calls if tool_calls else None,
        )

    def _mock_chat(
        self,
        messages: List[Dict[str, str]],
        tools: Optional[List[Dict[str, Any]]] = None,
    ) -> OllamaMessage:
        """Return a mocked response for demo purposes.

        When tools are provided and the last user message suggests using a
        tool, return a mock tool call. Otherwise return a simple text
        response.
        """
        last_message = messages[-1]["content"] if messages else ""
        last_message_lower = last_message.lower()

        # Heuristic: if tools are provided and the message asks about
        # regulations, compliance, or rules, return a mock tool call.
        if tools:
            tool_keywords = ["regulation", "compliance", "rule", "verify", "check", "search", "prove"]
            if any(kw in last_message_lower for kw in tool_keywords):
                # Return a call to the first relevant-looking tool
                for tool_def in tools:
                    name = tool_def.get("function", {}).get("name", "")
                    if any(kw in name for kw in ["regulation", "compliance", "proof", "verify", "search"]):
                        return OllamaMessage(
                            role="assistant",
                            content=None,
                            tool_calls=[{
                                "function": {
                                    "name": name,
                                    "arguments": json.dumps({"query": last_message}),
                                }
                            }],
                        )

        # Default text response
        mock_responses = {
            "invest": "I cannot recommend this investment without verifying compliance.",
            "suitability": "Let me check the suitability requirements for this scenario.",
            "compliance": "I will verify compliance against the applicable regulations.",
        }
        for keyword, response_text in mock_responses.items():
            if keyword in last_message_lower:
                return OllamaMessage(role="assistant", content=response_text)

        return OllamaMessage(
            role="assistant",
            content="I understand. Let me analyze this from a regulatory perspective.",
        )

    async def generate(
        self,
        prompt: str,
        system: Optional[str] = None,
        options: Optional[Dict[str, Any]] = None,
    ) -> str:
        """Simple text generation (non-chat)."""
        messages: List[Dict[str, str]] = []
        if system:
            messages.append({"role": "system", "content": system})
        messages.append({"role": "user", "content": prompt})

        result = await self.chat(messages, options=options)
        return result.content or ""


# Convenience singleton
_ollama_adapter: Optional[OllamaAdapter] = None


def get_ollama_adapter() -> OllamaAdapter:
    """Get or create the global Ollama adapter instance."""
    global _ollama_adapter
    if _ollama_adapter is None:
        _ollama_adapter = OllamaAdapter()
    return _ollama_adapter


def reset_ollama_adapter() -> None:
    """Reset the global adapter instance (useful for testing)."""
    global _ollama_adapter
    _ollama_adapter = None


__all__ = [
    "OllamaAdapter",
    "OllamaMessage",
    "get_ollama_adapter",
    "reset_ollama_adapter",
]
