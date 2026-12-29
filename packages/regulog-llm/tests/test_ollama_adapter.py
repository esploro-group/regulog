"""Unit tests for the Ollama Cloud adapter.

Mock-mode tests run without the optional ``ollama`` SDK installed. Real
SDK round-trip tests are gated by :func:`pytest.importorskip` so the
suite passes in lean CI environments.
"""

from __future__ import annotations

from unittest.mock import MagicMock, patch

import pytest

from regulog_llm.ollama import OllamaAdapter, OllamaMessage


class TestOllamaAdapterMockMode:
    """Test adapter in mock mode (no API key)."""

    @pytest.mark.parametrize("setting", [None, "0"])
    def test_hosted_requires_key(self, monkeypatch, setting):
        monkeypatch.delenv("OLLAMA_API_KEY", raising=False)
        monkeypatch.delenv("REGULOG_LLM_MOCK", raising=False)
        if setting:
            monkeypatch.setenv("REGULOG_LLM_MOCK", setting)
        with pytest.raises(ValueError, match="OLLAMA_API_KEY"):
            OllamaAdapter(host="https://ollama.com")
        assert OllamaAdapter(host="https://ollama.com", mock_mode=True).mock_mode

    def test_mock_mode_explicit(self):
        """Adapter respects explicit ``mock_mode=True``."""
        adapter = OllamaAdapter(api_key="fake", mock_mode=True)
        assert adapter.mock_mode is True

    def test_mock_chat_text_response(self):
        """Mock mode returns a text response for general queries."""
        adapter = OllamaAdapter(mock_mode=True)
        msg = adapter._mock_chat([{"role": "user", "content": "Hello"}])
        assert msg.role == "assistant"
        assert msg.content is not None
        assert len(msg.content) > 0
        assert msg.tool_calls is None

    def test_mock_chat_invest_response(self):
        """Mock mode returns invest-related text for investment queries."""
        adapter = OllamaAdapter(mock_mode=True)
        msg = adapter._mock_chat([{"role": "user", "content": "I want to invest in crypto"}])
        assert msg.content is not None
        assert "cannot recommend" in msg.content.lower() or "verif" in msg.content.lower()

    def test_mock_chat_tool_call(self):
        """Mock mode returns tool call when tools are provided and query matches keywords."""
        adapter = OllamaAdapter(mock_mode=True)
        tools = [
            {
                "type": "function",
                "function": {
                    "name": "regulation_search",
                    "description": "Search regulations",
                    "parameters": {"type": "object", "properties": {"query": {"type": "string"}}},
                },
            }
        ]
        msg = adapter._mock_chat(
            [{"role": "user", "content": "What regulations apply?"}],
            tools=tools,
        )
        assert msg.role == "assistant"
        assert msg.tool_calls is not None
        assert len(msg.tool_calls) > 0
        assert "regulation_search" == msg.tool_calls[0]["function"]["name"]

    @pytest.mark.asyncio
    async def test_mock_generate(self):
        """Mock generate returns text."""
        adapter = OllamaAdapter(mock_mode=True)
        text = await adapter.generate("Explain compliance")
        assert isinstance(text, str)
        assert len(text) > 0


class TestOllamaAdapterConfig:
    """Test adapter configuration."""

    def test_model_default(self):
        """Default model is ``llama3.3:latest``."""
        adapter = OllamaAdapter(mock_mode=True)
        assert adapter.model == "llama3.3:latest"

    def test_model_override(self):
        """Model can be overridden via constructor."""
        adapter = OllamaAdapter(model="qwen3", mock_mode=True)
        assert adapter.model == "qwen3"

    def test_host_default(self, monkeypatch):
        monkeypatch.delenv("OLLAMA_HOST", raising=False)
        monkeypatch.delenv("OLLAMA_API_KEY", raising=False)
        adapter = OllamaAdapter(mock_mode=True)
        assert adapter.host == "http://localhost:11434"


@pytest.mark.asyncio
class TestOllamaAdapterAsync:
    """Test async methods."""

    async def test_async_chat_mock(self):
        """Async chat works in mock mode."""
        adapter = OllamaAdapter(mock_mode=True)
        msg = await adapter.chat([{"role": "user", "content": "Hello"}])
        assert isinstance(msg, OllamaMessage)
        assert msg.content is not None

    async def test_async_generate_mock(self):
        """Async generate works in mock mode."""
        adapter = OllamaAdapter(mock_mode=True)
        text = await adapter.generate("Hello")
        assert isinstance(text, str)


class TestOllamaAdapterRealSDK:
    """SDK-gated tests: run only if the optional ``ollama`` extra is installed."""

    @pytest.mark.asyncio
    async def test_chat_round_trip_with_mocked_client(self):
        """Real (non-mock-mode) chat path delegates to the underlying client."""
        pytest.importorskip("ollama")

        adapter = OllamaAdapter(api_key="test-key", mock_mode=False)

        fake_client = MagicMock()
        fake_client.chat.return_value = {
            "message": {
                "role": "assistant",
                "content": "Hello back",
                "tool_calls": None,
            }
        }
        adapter._client = fake_client

        with patch.object(adapter, "mock_mode", False):
            response = await adapter.chat([{"role": "user", "content": "Hello"}])

        assert isinstance(response, OllamaMessage)
        assert response.role == "assistant"
        assert response.content == "Hello back"
        fake_client.chat.assert_called_once()
        kwargs = fake_client.chat.call_args.kwargs
        assert kwargs["model"] == adapter.model
        assert kwargs["messages"] == [{"role": "user", "content": "Hello"}]
        assert kwargs["stream"] is False
