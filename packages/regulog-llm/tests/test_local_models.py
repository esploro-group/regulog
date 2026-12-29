"""Exercise the installed SDKs against a synthetic HTTP endpoint only."""

import asyncio
import json
import threading
from http.server import BaseHTTPRequestHandler, HTTPServer

import pytest

from regulog_llm.ollama import OllamaAdapter


@pytest.fixture
def recorder():
    hits = []

    class Recorder(BaseHTTPRequestHandler):
        def do_POST(self):
            hits.append(self.path)
            self.send_error(403)

    with HTTPServer(("127.0.0.1", 0), Recorder) as proxy:
        thread = threading.Thread(target=proxy.serve_forever, args=(0.02,), daemon=True)
        thread.start()
        try:
            yield f"http://127.0.0.1:{proxy.server_port}"
        finally:
            proxy.shutdown()
            thread.join()
        assert not hits


@pytest.fixture
def server(monkeypatch, recorder):
    for name in ("OLLAMA_API_KEY", "OPENAI_API_KEY", "REGULOG_LLM_MOCK", "REGULOG_JUDGE_MODEL"):
        monkeypatch.delenv(name, raising=False)
    for name in ("NO_PROXY", "no_proxy"):
        monkeypatch.delenv(name, raising=False)
    # A local request must still reach the server with a recording proxy configured.
    for name in ("HTTP_PROXY", "http_proxy", "ALL_PROXY", "all_proxy"):
        monkeypatch.setenv(name, recorder)
    calls = []

    class Handler(BaseHTTPRequestHandler):
        def do_POST(self):
            body = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
            calls.append((self.path, body))
            if getattr(self.server, "redirect", False):
                self.send_response(307)
                self.send_header("Location", recorder + "/redirect")
                self.end_headers()
                return
            message = {"role": "assistant", "content": self.server.reply}
            data = (
                {"message": message, "done": True}
                if self.path == "/api/chat"
                else {
                    "id": "local",
                    "model": body["model"],
                    "created": 0,
                    "object": "chat.completion",
                    "choices": [{"index": 0, "finish_reason": "stop", "message": message}],
                }
            )
            self.send_response(200)
            self.send_header("Content-Type", "application/json")
            self.end_headers()
            self.wfile.write(json.dumps(data).encode())

    with HTTPServer(("127.0.0.1", 0), Handler) as http:
        url = f"http://127.0.0.1:{http.server_port}"
        monkeypatch.setenv("OLLAMA_HOST", url)
        monkeypatch.setenv("OPENAI_BASE_URL", url + "/v1")
        thread = threading.Thread(target=http.serve_forever, args=(0.02,), daemon=True)
        thread.start()
        try:
            yield http, calls
        finally:
            http.shutdown()
            thread.join()


def test_keyless_chat(server):
    pytest.importorskip("ollama")
    http, calls = server
    http.reply = "from loopback"
    adapter = OllamaAdapter(model="local")
    reply = asyncio.run(adapter.chat([{"role": "user", "content": "test"}]))
    assert reply.content == http.reply
    assert adapter.is_available() and not adapter.mock_mode
    assert [path for path, _ in calls] == ["/api/chat"]


def test_judge(server, monkeypatch):
    pytest.importorskip("requests")
    from regulog_core.llm_judge import OllamaChatJudge
    from regulog_core.types import JurisdictionType, Principle

    http, calls = server
    http.reply = '{"test":true}'
    monkeypatch.setenv("REGULOG_JUDGE_MODEL", "local")
    judge = OllamaChatJudge()
    assert judge.model_id == "local"
    principle = Principle(
        principle_id="demo",
        text="example",
        jurisdiction="ZZ",
        jurisdiction_type=JurisdictionType.PRINCIPLE_BASED,
        clusters=[],
        escalation_threshold=0.6,
        source="fixture",
    )
    assert judge(principle, "sample") == {"test": True}
    ((path, body),) = calls
    assert path == "/api/chat" and body["format"] == "json"
    assert body["options"]["num_predict"] > 128


def test_local_openai_requires_installed_model_name(server, monkeypatch):
    pytest.importorskip("openai")
    from regulog_llm.openai import OpenAIProofGenerator

    monkeypatch.delenv("REGULOG_LLM_MODEL", raising=False)
    with pytest.raises(ValueError, match="local model"):
        OpenAIProofGenerator()
    bridge = pytest.importorskip("regulog_carveout.llm")
    with pytest.raises(ValueError, match="REGULOG_LLM_MODEL"):
        bridge.LLMFactExtractor()
    monkeypatch.setenv("REGULOG_LLM_MODEL", "local")
    assert bridge.LLMFactExtractor().model == "local"
    assert not server[1]


def test_facts(server):
    pytest.importorskip("openai")
    bridge = pytest.importorskip("regulog_carveout.llm")
    http, calls = server
    http.reply = '{"facts":[]}'
    extractor = bridge.LLMFactExtractor(model="local")
    assert extractor.available()
    assert extractor.extract("sample", None, {}) == []
    ((path, body),) = calls
    assert path == "/v1/chat/completions"
    assert body["response_format"]["json_schema"]["strict"] is True


def test_proof(server):
    pytest.importorskip("openai")
    from regulog_llm.openai import OpenAIProofGenerator
    from regulog_runtime.proof_generator import ProofGenerationContext
    from regulog_llm import ModelResponseError

    http, calls = server
    http.reply = "deliberately malformed proof"
    generator = OpenAIProofGenerator(model="local", include_examples=False)
    context = ProofGenerationContext(
        scenario={"product": "sample"}, regulations=[], client_profile={}
    )
    with pytest.raises(ModelResponseError):
        asyncio.run(generator.generate_proof(context))
    assert generator.last_response == http.reply
    assert [path for path, _ in calls] == ["/v1/chat/completions"]


def test_judge_requires_model(monkeypatch):
    from regulog_core.llm_judge import OllamaChatJudge

    monkeypatch.delenv("REGULOG_JUDGE_MODEL", raising=False)
    with pytest.raises(ValueError, match="REGULOG_JUDGE_MODEL"):
        OllamaChatJudge()
    assert OllamaChatJudge(model_id="explicit").model_id == "explicit"


def test_hosted_judge_requires_key(monkeypatch):
    from regulog_core.llm_judge import OllamaChatJudge

    monkeypatch.delenv("OLLAMA_API_KEY", raising=False)
    with pytest.raises(ValueError, match="OLLAMA_API_KEY"):
        OllamaChatJudge(model_id="fixture", base_url="https://OLLAMA.COM.")


def test_stopped_server_never_returns_mock(monkeypatch):
    ollama = pytest.importorskip("ollama")
    monkeypatch.delenv("OLLAMA_API_KEY", raising=False)
    monkeypatch.delenv("REGULOG_LLM_MOCK", raising=False)

    def unavailable(self, **kwargs):
        raise ConnectionError("Ollama unavailable")

    # A closed port can time out or refuse connections depending on the OS.
    monkeypatch.setattr(ollama.Client, "chat", unavailable)
    adapter = OllamaAdapter(host="http://127.0.0.1:11434")
    assert not adapter.mock_mode
    with pytest.raises(ConnectionError, match="Ollama unavailable"):
        asyncio.run(adapter.chat([{"role": "user", "content": "Hello"}]))


def test_mock_precedence(server):
    http, calls = server
    with pytest.MonkeyPatch.context() as env:
        env.setenv("REGULOG_LLM_MOCK", "1")
        assert OllamaAdapter().mock_mode
        assert not OllamaAdapter(mock_mode=False).mock_mode
        env.setenv("REGULOG_LLM_MOCK", "0")
        assert not OllamaAdapter().mock_mode
        assert OllamaAdapter(mock_mode=True).mock_mode
        env.setenv("REGULOG_LLM_MOCK", "typo")
        with pytest.raises(ValueError, match="REGULOG_LLM_MOCK"):
            OllamaAdapter()
    assert not calls


@pytest.mark.parametrize(
    "url",
    [
        "http://localhost:8080/v1",
        "http://[::1]/v1",
        "http://10.2.3.4",
        "https://192.168.1.1:1234",
        "http://172.16.10.12",
        "http://[fd00::1]:1234",
    ],
)
def test_local_configuration(url, monkeypatch):
    from regulog_core.model_endpoint import local_endpoint

    assert local_endpoint(url)
    monkeypatch.delenv("OLLAMA_API_KEY", raising=False)
    monkeypatch.delenv("REGULOG_LLM_MOCK", raising=False)
    assert not OllamaAdapter(host=url).mock_mode


@pytest.mark.parametrize(
    "url",
    [
        "",
        "https://api.openai.com/v1",
        "https://localhost.example",
        "https://localhost@not-local.example",
        "http://[::1",
        "http://127.0.0.1:bad",
        "ftp://localhost",
        "http://172.32.0.1",
    ],
)
def test_no_keyless_public_fallback(url, monkeypatch):
    pytest.importorskip("openai")
    from regulog_llm.openai import OpenAIProofGenerator

    monkeypatch.delenv("OPENAI_API_KEY", raising=False)
    monkeypatch.setenv("OPENAI_BASE_URL", url)
    with pytest.raises(ValueError, match="API key"):
        OpenAIProofGenerator()
    assert not pytest.importorskip("regulog_carveout.llm").llm_configured()


@pytest.mark.parametrize(
    "host,expected",
    [
        ("localhost", "http://localhost:11434"),
        ("127.0.0.1", "http://127.0.0.1:11434"),
        (":11434", "http://127.0.0.1:11434"),
        ("[::1]", "http://[::1]:11434"),
        ("http://localhost", "http://localhost"),
    ],
)
def test_adapter_and_judge_agree_on_default_port(host, expected, monkeypatch):
    from regulog_core.llm_judge import OllamaChatJudge

    monkeypatch.delenv("OLLAMA_API_KEY", raising=False)
    monkeypatch.delenv("REGULOG_LLM_MOCK", raising=False)
    assert OllamaAdapter(host=host).host == expected
    assert OllamaChatJudge(model_id="local", base_url=host).base_url == expected


def test_key_only_destination_and_bare_host(monkeypatch):
    from regulog_core.llm_judge import OllamaChatJudge

    monkeypatch.delenv("OLLAMA_HOST", raising=False)
    monkeypatch.setenv("OLLAMA_API_KEY", "fixture")
    monkeypatch.delenv("REGULOG_LLM_MOCK", raising=False)
    hosted = OllamaAdapter()
    assert hosted.host == "https://ollama.com" and not hosted.mock_mode
    monkeypatch.setenv("OLLAMA_HOST", "127.0.0.1:9000")
    assert OllamaChatJudge(model_id="local").base_url == "http://127.0.0.1:9000"
    assert OllamaAdapter(mock_mode=True).host == "http://127.0.0.1:9000"


def test_redirects_never_reach_recorder(server):
    ollama = pytest.importorskip("ollama")
    openai = pytest.importorskip("openai")
    bridge = pytest.importorskip("regulog_carveout.llm")
    from regulog_llm.openai import OpenAIProofGenerator
    from regulog_core.llm_judge import OllamaChatJudge
    from regulog_core.types import JurisdictionType, Principle

    http, calls = server
    http.redirect = True
    messages = [{"role": "user", "content": "sample"}]
    with pytest.raises(ollama.ResponseError):
        asyncio.run(OllamaAdapter().chat(messages))
    p = Principle(
        principle_id="demo",
        text="example",
        jurisdiction="ZZ",
        jurisdiction_type=JurisdictionType.PRINCIPLE_BASED,
        clusters=[],
        escalation_threshold=0.6,
        source="fixture",
    )
    with pytest.raises(ValueError, match="redirect"):
        OllamaChatJudge(model_id="local")(p, "sample")
    with pytest.raises(openai.APIStatusError):
        bridge.openai_complete("local")("sample", {})
    with pytest.raises(openai.APIStatusError):
        OpenAIProofGenerator(model="local").client.chat.completions.create(
            model="local", messages=messages
        )
    assert len(calls) == 4
