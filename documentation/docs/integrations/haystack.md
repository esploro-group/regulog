# Haystack

From the checkout root with Python 3.11 or newer, run
`uv sync --frozen --package regulog-integrations --extra haystack`.

Haystack collects anonymous usage telemetry by default. To opt out, set
`HAYSTACK_TELEMETRY_ENABLED=False` before importing Haystack.

Use Haystack's native confirmation hook with your chat generator and tools.
The wildcard covers every tool. Replace it with a tool name or tuple of names
to gate only those calls.

```python
from haystack.components.agents import Agent
from haystack.hooks.human_in_the_loop import ConfirmationHook
from regulog_integrations import RegulogConfirmationStrategy


def build_agent(generator, tools):
    hook = ConfirmationHook(confirmation_strategies={"*": RegulogConfirmationStrategy()})
    return Agent(chat_generator=generator, tools=tools, hooks={"before_tool": [hook]})
```

A compliant release allows execution and includes the proof ID in feedback.
Blocked calls, unknown verdicts, failed checks and escalations are rejected by
default. To ask a person about genuine escalations, pass
`on_escalated="delegate", delegate=reviewer` to the strategy, where
`reviewer` is a configured Haystack `BlockingConfirmationStrategy`.
Verifier and decision sink failures still reject the call.

Use `gate=` to supply a configured `ComplianceGate`. By default the check uses
a string `scenario` argument or the tool name and sorted JSON arguments.
For model-controlled parameters, supply a trusted `describe(name, params)`
function that derives the scenario from the actual action and bind the client
profile on the gate. Only the default strategy can be serialized. Recreate
custom gates, callbacks and delegates at runtime.

When loading a trusted pipeline, include
`allowed_modules=["regulog_integrations.haystack"]` in `Pipeline.load(...)`.
