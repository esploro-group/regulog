# DSPy

Record every DSPy tool call and LM call as a regulog proof record. DSPy 3.5+
ships a callback API (`dspy.utils.callback.BaseCallback`, set with
`dspy.configure(callbacks=[...])`), and callbacks fit recording but not
gating: DSPy logs and swallows exceptions raised inside a callback handler.
So the adapter *records*; to block a refused tool call, wrap the tool with
`guard_tool`, which puts `ComplianceGate.guard` around the tool's function
before DSPy ever sees a result.

Install the optional extra from a checkout with Python 3.10 or newer.

```bash
uv sync --frozen --package regulog-integrations --extra dspy
```

## Record tool calls and LM calls

This example runs offline: a stub tool and `dspy.utils.DummyLM`, no API key.

```python
import json
from pathlib import Path

import dspy
from dspy.utils import DummyLM

from regulog_integrations.dspy import RegulogDSPyCallback

rules = json.loads(Path("examples/data/fca_sample_regulations.json").read_text())
callback = RegulogDSPyCallback(proof_dir="proofs")

tool = dspy.Tool(
    lambda product, amount: "placed",
    name="place_order",
    desc="Simulate an order.",
)

with dspy.context(lm=DummyLM([{"answer": "red"}]), callbacks=[callback]):
    result = tool(product="Bitcoin", amount=50000)
    predictor = dspy.Predict("question -> answer")
    predictor(question="What color is the sky?")

assert result == "placed"
assert callback.records[0]["verdict"]["kind"] == "tool_call"
assert callback.records[0]["inputs"]["tool"] == "place_order"
assert callback.records[0]["inputs"]["arguments_canonical_form"] == "sha256/json-sorted-compact-utf8/v1"
assert callback.records[1]["verdict"]["kind"] == "lm_call"
assert callback.records[1]["inputs"]["model"] == "dummy"
assert "Bitcoin" not in json.dumps(callback.records)
assert "What color is the sky?" not in json.dumps(callback.records)
```

Every record carries the tool name, the call id, the SHA-256 digest of the
argument JSON and the digest recipe's name
(`sha256/json-sorted-compact-utf8/v1`), or the model name for an LM call.
The arguments, the prompt and the response text stay out of the records.
With `RegulogDSPyCallback(include_lm_text=True)` the LM record adds the
visible output text; the prompt stays out either way.

With `proof_dir=` the records are written as one JSON file each and chained
by `prev_record_sha256`, so after a run:

```bash
regulog verify-record --chain proofs/
```

proves no record was dropped or edited. Pass `sink=` (a callable taking a
record) to send records anywhere else. Because DSPy swallows callback
errors, a sink or writer failure is logged and counted on
`callback.dropped` — it never raises. A recorder that must never miss a
record has to be checked with the chain verification above.

## Block a refused call

Wrap the tool with `guard_tool` so the gate answers before the function
runs. The gate fails closed: an unknown product or a verifier error blocks.

```python
from regulog_integrations.base import ComplianceGate
from regulog_integrations.dspy import guard_tool

def place_order(product: str, amount: int) -> str:
    """Place a buy order for the client."""
    return "placed"

gate = ComplianceGate(
    regulations=rules, client_profile={"knowledge_score": 2, "is_retail": True}
)
tool = guard_tool(gate, dspy.Tool(place_order, name="place_order"))

result = tool(product="Bitcoin", amount=50000)
assert "COBS_22_2_1R" in result
assert gate.decisions[-1]["verdict"] == "blocked"
```

On a block the tool returns the formatted verdict text (the agent sees why);
build the gate with `on_block="raise"` to get `ComplianceBlocked` instead.
