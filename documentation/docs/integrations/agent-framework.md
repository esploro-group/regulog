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
- Each proof contains the tool name, request ID, the function call's
  `call_id`, the session id, the active trace id, the approval flag and the
  SHA-256 digest of the argument JSON. `call_id`, `session_id` and
  `trace_id` are `null` when the framework gives none. The arguments
  themselves stay out of these proofs.
- `request_id` plus `call_id` identify the *decision*; the proof id
  identifies one *record* of it. Call ids are reused across runs, so the
  session id (and the trace id when the framework provides one) is what
  joins an approval record to the right call after a restart.
- The digest is named, not just computed: `arguments_canonical_form` is
  `sha256/json-sorted-compact-utf8/v1` — SHA-256 over the UTF-8 bytes of the
  argument JSON with sorted keys, compact separators and non-ASCII characters
  kept as UTF-8. Re-serialize the arguments that way to re-derive
  `arguments_sha256`; if the bytes ever change, the name changes with them.
- `gate.decisions` holds the scenario and policy result. An approved call
  also carries the approval there: `approved`, `request_id` and the same
  `call_id` / `session_id` / `trace_id` as the audit record. Use a custom
  `describe` to select which fields appear in the scenario. Otherwise the
  guard uses the string `scenario` argument or falls back to the tool name
  and JSON arguments. Keep profiles on the gate when callers must not
  choose them.

By default, the guard checks every function and returns the formatted
verdict to the model on a block or a failed check. For a narrower scope,
construct `RegulogFunctionMiddleware(gate, describe, tools=["place_order"])`
and pair it with `RegulogApprovalAudit()`. Other functions pass through.
Set `on_block="terminate"` on the function middleware to stop the loop
with the verdict instead of continuing to another model turn.
