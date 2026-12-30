# Local model servers

Use synthetic prompts first. A local URL alone does not establish where a model
runs. Check the installed model, server configuration and network policy.
A daemon can route cloud models off-site. Do not use a cloud model for local work.

| Caller | Server API | Configuration |
|---|---|---|
| OllamaAdapter | POST /api/chat, tools for function calling | OLLAMA_HOST defaults to http://localhost:11434 without a key. Set OLLAMA_MODEL to an installed model. |
| OllamaChatJudge | POST /api/chat, JSON mode and seed | Supply model_id or REGULOG_JUDGE_MODEL. The default num_predict is 1024. |
| LLMFactExtractor | POST /v1/chat/completions, strict JSON Schema | Set OPENAI_BASE_URL including /v1 and REGULOG_LLM_MODEL. Verify extracted facts manually. |
| OpenAIProofGenerator | POST /v1/chat/completions, plain chat | Set OPENAI_BASE_URL and pass the installed model explicitly. A successful chat does not establish that a proof is valid. |

Local OpenAI-compatible clients require an explicit model name. Set
`REGULOG_LLM_MODEL` to an installed model for the ingestion tour in LLM mode
and for `regulog verify --llm-facts`. The tour also checks for `OPENAI_API_KEY`
before enabling LLM mode. Use only credentials intended for that server.

Set REGULOG_LLM_MOCK=1 to request demo responses from OllamaAdapter or 0
to require real calls. The constructor mock_mode takes precedence. Hosted Ollama
requires OLLAMA_API_KEY for real requests. A missing hosted key raises a
configuration error. A stopped local server raises a connection error.
Neither failure enables demo responses.

For compatibility, OllamaAdapter with only a key still targets ollama.com.
Set the host explicitly before using a local token. OllamaChatJudge defaults
to localhost. Use a full HTTP(S) URL with a port for both. Local clients
ignore proxy and CA bundle environment settings (including `SSL_CERT_FILE`
and `REQUESTS_CA_BUNDLE`) and do not follow redirects. A local HTTPS
server using a private CA needs a separate trust configuration.
Client settings do not control how the server routes requests.

Use a clean shell. Set OLLAMA_API_KEY or OPENAI_API_KEY only to a token meant
for that server. With no key on a loopback or private IP URL the OpenAI SDK
uses a nonsecret placeholder bearer value. A private network is not a guarantee
of trust. Use HTTPS and authentication outside loopback. For DNS names other
than localhost, supply the server key explicitly for OpenAI-compatible clients.

## Check the judge configuration offline

Constructing a judge validates the settings without calling the server.
Pass the model and address explicitly to ignore shell defaults.

```python
from regulog_core.llm_judge import OllamaChatJudge

judge = OllamaChatJudge(model_id="qwen2.5-coder:0.5b", base_url="127.0.0.1", api_key=None)
assert judge.base_url == "http://127.0.0.1:11434"
assert judge.num_predict == 1024
```

## Reproduce locally

From a checkout with uv, use Python 3.12. No server software ships with regulog.
The following smoke check assumes Ollama is already running locally with
qwen2.5-coder:0.5b installed. Replace that tag throughout with your local model
if necessary. Use only the clients supported by your server.

```sh
uv sync --python 3.12 --frozen --package regulog-llm --package regulog-carveout --package regulog-core --package regulog-cli --package regulog-server --all-extras
unset OLLAMA_API_KEY OPENAI_API_KEY REGULOG_LLM_MOCK
export OLLAMA_HOST=http://127.0.0.1:11434
export OPENAI_BASE_URL="$OLLAMA_HOST/v1"
export OLLAMA_MODEL=qwen2.5-coder:0.5b
export REGULOG_JUDGE_MODEL="$OLLAMA_MODEL" REGULOG_LLM_MODEL="$OLLAMA_MODEL"
export NO_PROXY=127.0.0.1,localhost no_proxy=127.0.0.1,localhost
.venv/bin/python - <<'PY'
import asyncio
from regulog_llm.ollama import OllamaAdapter
from regulog_llm.openai import OpenAIProofGenerator
from regulog_carveout.llm import openai_complete
from regulog_core.llm_judge import OllamaChatJudge
from regulog_core.types import Principle, JurisdictionType
a = OllamaAdapter()
assert a.is_available() and not a.mock_mode
messages = [{"role": "user", "content": "Reply with OK."}]
print("Ollama chat", bool(asyncio.run(a.chat(messages)).content))
judge = OllamaChatJudge()
p = Principle(principle_id="demo", text="State the price", jurisdiction="ZZ",
              jurisdiction_type=JurisdictionType.PRINCIPLE_BASED, clusters=[],
              escalation_threshold=0.6, source="fixture")
print("Judge JSON", isinstance(judge(p, "Price is 5."), dict))
g = OpenAIProofGenerator(model=a.model)
r = g.client.chat.completions.create(model=a.model, messages=messages, max_tokens=16)
print("Proof client chat", bool(r.choices[0].message.content))
schema = {"type":"object","properties":{"test":{"type":"boolean"}},
          "required":["test"],"additionalProperties":False}
print("Structured reply", openai_complete(a.model)("Return test true.", schema))
PY
```

Local smoke results on 28 December 2026 with Ollama 0.40.19, ollama SDK 0.6.2,
OpenAI SDK 1.83.0 and the model above included a nonempty
chat reply, a JSON object from the judge, a nonempty proof-client chat
reply and a structured test value of true. These check connectivity and
response shapes. They do not measure decision quality or tool execution.

The [issue report](https://github.com/esploro-group/regulog/issues/96)
describes mullama 0.5.1 on port 8080. Plain chat worked in that report,
but tools and JSON mode were ignored, strict schemas failed, and generation
was capped at 128 tokens without num_predict. This version was not rerun here.
For llama.cpp or vLLM, check the server's supported endpoints and schema
handling separately. No live server is required for the loopback tests.

```sh
.venv/bin/python -m pytest -q packages/regulog-llm/tests/test_local_models.py
```
