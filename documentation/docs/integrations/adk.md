# Google ADK

`RegulogAdkPlugin` is a [Google Agent Development Kit](https://google.github.io/adk-docs/)
plugin that checks each tool call with regulog before it runs. A tool runs only
if the gate returns both `compliant=True` and `verdict="released"`.

Install the optional extra from a checkout with Python 3.11 or newer.

```bash
uv sync --frozen --package regulog-integrations --extra adk
```

## Check a tool call offline

This example uses the sample rules and a fixed client profile. It calls the
plugin's hook directly, without a model or API key.

```python
import json
from pathlib import Path

from google.adk.tools import FunctionTool
from regulog_integrations.adk import RegulogAdkPlugin
from regulog_integrations.base import ComplianceGate

rules = json.loads(Path("examples/data/fca_sample_regulations.json").read_text())
gate = ComplianceGate(
    regulations=rules, client_profile={"knowledge_score": 2, "is_retail": True}
)

def describe(name, args):
    return f"Buy £{args['amount']:,} of {args['product']} for the client"

def place_order(product: str, amount: int) -> str:
    """Simulate an order."""
    return "placed"

plugin = RegulogAdkPlugin(gate, describe, tools=["place_order"])
result = await plugin.before_tool_callback(
    tool=FunctionTool(place_order),
    tool_args={"product": "Bitcoin", "amount": 50000},
    tool_context=None,
)
assert "COBS_22_2_1R" in result["error"]
assert result["regulog"]["verdict"] == "blocked"
```

## Add it to an app

```python
from google.adk.agents import LlmAgent
from google.adk.apps import App

agent = LlmAgent(name="adviser", model="gemini-2.5-flash", tools=[place_order])
app = App(name="adviser_app", root_agent=agent, plugins=[plugin])
```

Running this app calls a live model.

## Register regulog first

Put `RegulogAdkPlugin` first in `plugins`. ADK stops at the first plugin whose
`before_tool_callback` returns a value, so a plugin ahead of regulog can answer
a call without regulog checking or recording it.

Later plugins, and an agent's own `before_tool_callback`, run after regulog
releases a call and receive the same arguments dict. They must not change it:
the tool would run with arguments regulog did not check.

## What the model receives

A released call runs normally. Otherwise the tool does not run and the model
receives this dict as the tool result:

- `error`: the verdict as text, with the rules cited and the proof ID.
- `regulog`: the [result dict](index.md#the-result-dict).

Any exception while describing or checking the call blocks it, with an
`escalated` verdict. Every check is recorded in `gate.decisions`.

## Options

- `gate`, or `verifier`, `regulations` and `client_profile` to build one. Pin the
  profile when callers must not choose it: without one, the plugin reads a
  `client_profile` argument from the call.
- `describe(tool_name, args)` returns the scenario to check. Without it the plugin
  uses the string `scenario` argument, or falls back to the tool name and JSON arguments.
- `tools` limits the check to the named tools; others run unchecked. By default
  every tool is checked, including ADK's `transfer_to_agent`, so name your
  action tools in an app that hands over between agents.

The plugin sees only the tools ADK itself runs. Tools that run inside the model
provider, such as Gemini's built-in Google Search, do not reach this hook.
