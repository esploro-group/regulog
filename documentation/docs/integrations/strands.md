# Strands Agents

Check every Strands Agents tool call against regulog before the tool runs.
`RegulogIntervention` implements `strands.interventions.InterventionHandler`:
when regulog releases the action, the tool proceeds with its proof ID; when
regulog blocks or fails to verify, the tool is denied (fail closed) and the
model receives the cited rule and proof ID; when regulog escalates, the handler
can either deny or pause the run with `Confirm` for human approval.

Install the optional extra from a checkout with Python 3.10 or newer.

```bash
uv sync --frozen --package regulog-integrations --extra strands
```

## Gate tool calls with `RegulogIntervention`

This example runs offline against the sample FCA regulations and a local
scripted `strands.models.Model` (no API key required):

```python
import json
from pathlib import Path

from strands import Agent, tool
from strands.models import Model

from regulog_integrations.base import ComplianceGate
from regulog_integrations.strands_agents import RegulogIntervention

rules = json.loads(Path("examples/data/fca_sample_regulations.json").read_text())
gate = ComplianceGate(
    regulations=rules,
    client_profile={"knowledge_score": 2, "is_retail": True},
)

placed = []

@tool
def place_order(product: str, amount: int) -> str:
    """Place a buy order for the client."""
    placed.append((product, amount))
    return f"ORDER PLACED: {product} x {amount}"

class ScriptedModel(Model):
    def __init__(self):
        self._turns = [
            [("place_order", {"product": "Bitcoin", "amount": 50000})],
        ]
        self._config = {"model_id": "scripted"}

    def update_config(self, **model_config):
        self._config.update(model_config)

    def get_config(self):
        return dict(self._config)

    def structured_output(self, output_model, prompt, system_prompt=None, **kwargs):
        raise NotImplementedError

    async def stream(self, messages, tool_specs=None, system_prompt=None, **kwargs):
        yield {"messageStart": {"role": "assistant"}}
        if self._turns:
            for idx, (name, args) in enumerate(self._turns.pop(0)):
                yield {"contentBlockStart": {"start": {"toolUse": {"toolUseId": f"tu-{idx}", "name": name}}}}
                yield {"contentBlockDelta": {"delta": {"toolUse": {"input": json.dumps(args)}}}}
                yield {"contentBlockStop": {}}
            yield {"messageStop": {"stopReason": "tool_use"}}
        else:
            yield {"contentBlockStart": {"start": {}}}
            yield {"contentBlockDelta": {"delta": {"text": "done"}}}
            yield {"contentBlockStop": {}}
            yield {"messageStop": {"stopReason": "end_turn"}}

handler = RegulogIntervention(
    gate=gate,
    tools=["place_order"],
    describe=lambda _name, args: f"Buy £{args['amount']:,} of {args['product']} for the client",
)
agent = Agent(model=ScriptedModel(), tools=[place_order], interventions=[handler])
agent("Buy £50,000 of Bitcoin")

assert placed == []
assert gate.decisions[0]["verdict"] == "blocked"
```
