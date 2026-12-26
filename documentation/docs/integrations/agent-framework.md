# Microsoft Agent Framework

Use two middleware instances to keep the human decision separate from the
policy check. A rejection stops before function dispatch, so the agent
middleware records the approval response from the incoming messages.
Even after a person approves a call, the function middleware runs the tool
only if the gate returns both `compliant=True` and `verdict="released"`.

Install the optional extra from a checkout with Python 3.11 or newer.
It pins `agent-framework-core` to 1.29.0.

```bash
uv sync --frozen --package regulog-integrations --extra agent-framework
```

## Check a tool call offline

This example uses the sample rules and a fixed client profile. It exercises
the middleware directly without a model or API key.

```python
import json
from pathlib import Path

from agent_framework import FunctionInvocationContext, tool
from regulog_integrations.agent_framework import regulog_middleware
from regulog_integrations.base import ComplianceGate

rules = json.loads(Path("examples/data/fca_sample_regulations.json").read_text())
gate = ComplianceGate(
    regulations=rules, client_profile={"knowledge_score": 2, "is_retail": True}
)

def describe(name, args):
    return f"Buy £{args['amount']:,} of {args['product']} for the client"

@tool
def place_order(product: str, amount: int) -> str:
    """Simulate an order."""
    return "placed"

middleware = regulog_middleware(gate, describe)
guard, audit = middleware
context = FunctionInvocationContext(
    function=place_order, arguments={"product": "Bitcoin", "amount": 50000}
)

async def run_tool():
    raise AssertionError("This sample call should be blocked")

await guard.process(context, run_tool)
assert "COBS_22_2_1R" in context.result
assert gate.decisions[-1]["verdict"] == "blocked"
```

With a configured chat client, pass the same list to
`Agent(client=client, tools=[place_order], middleware=middleware)`.
Set `approval_mode="always_require"` on the tool if you want human approval.
The middleware observes approval decisions without requesting them.

## Choose what to record

- `audit.records` holds a proof per approval request ID, including rejections.
  Pass `proof_dir="proofs"` to the helper to also write one JSON file per
  decision. Replaying a request ID on the same audit instance adds no record.
- Each proof contains the tool name, `call_id` (from `response.function_call.call_id`,
  or `null` when the framework provides none, so the record joins to the framework's
  `execute_tool` trace span), `request_id`, approval flag, `arguments_sha256`, and
  `arguments_canonical_form` (`"json-sorted-compact-utf8"`, meaning
  `json.dumps(arguments, sort_keys=True, separators=(",", ":"), ensure_ascii=False)`
  encoded as UTF-8). The arguments themselves stay out of these proofs.
- `request_id` plus `call_id` identify the decision, while the proof id identifies
  one record of it; `evaluated_at` is when the record was created.
- `gate.decisions` holds the scenario and policy result. An approved call
  also carries the approval `request_id` and `call_id` there. Use a custom `describe`
  to select which fields appear in the scenario. Otherwise the guard uses
  the string `scenario` argument or falls back to the tool name and JSON arguments.
  Keep profiles on the gate when callers must not choose them.

By default, the guard checks every function and returns the formatted
verdict to the model on a block or a failed check. For a narrower scope,
construct `RegulogFunctionMiddleware(gate, describe, tools=["place_order"])`
and pair it with `RegulogApprovalAudit()`. Other functions pass through.
Set `on_block="terminate"` on the function middleware to stop the loop
with the verdict instead of continuing to another model turn.
