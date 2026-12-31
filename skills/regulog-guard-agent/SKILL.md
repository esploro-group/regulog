---
name: regulog-guard-agent
description: Add a regulog compliance gate to an AI agent so it checks an action before taking it and blocks it when a rule says no. Use when someone asks to gate, check or block an action their agent would take — for their LangChain, LangGraph, CrewAI, AutoGen or Claude Agent SDK agent, or any Python function an agent calls such as send_promotion, place_order or send_payment — with an audit record of why. Not for general questions about those frameworks.
---

# Put regulog between an agent and its actions

`ComplianceGate.guard` wraps the function that takes the action. The function runs only when regulog's verdict is `released`; otherwise the agent gets back `blocked` or `escalated` with the rule and the proof id, and nothing is sent.

## Steps

1. **Find the action.** Locate the tool or function that sends, pays, trades or recommends. Confirm with the user which one to guard; guard the action itself, not only the prompt.
2. **Install regulog** from a source checkout (it is not on PyPI). At the checkout root, run
   `uv sync --frozen --package regulog-integrations --extra <framework>`
   with `<framework>` one of `langchain`, `langgraph`, `crewai`, `autogen`, `claude`, `pydantic-ai`, `agent-framework` or `adk`.
   Run scripts with `uv run --no-sync python your_script.py`. Add `--extra search` only for bundled retrieval.
   For installation into a separate environment, supply both local package directories as described in
   `documentation/docs/getting-started/installation.md`. For carveout packs, follow `documentation/docs/carveout.md` (Python 3.10+).
3. **Choose the rules** with the user (see the `regulog-check` skill): a carveout pack (`CarveoutVerifier("<pack-id>")` from `regulog_carveout`), their own rules (`regulations=[{"id": ..., "text": ...}]`), or a sample pack for a demo only.
4. **Wrap the action**, following the adapter page for their framework, not memory:
   https://github.com/esploro-group/regulog/tree/main/documentation/docs/integrations
   The core pattern:

   ```python
   from regulog_integrations.base import ComplianceGate
   gate = ComplianceGate(regulations=rules, client_profile={"is_retail": True})

   @gate.guard(describe=lambda product, amount: f"Buy £{amount:,} of {product}")
   def place_order(product: str, amount: int) -> str: ...
   ```

   `client_profile` pins the profile so the agent cannot change it; without it the gate reads a `client_profile` argument from the call. If you build a `ComplianceVerifier` yourself, keep its default `on_no_relevant_rule="escalate"`; never switch it to `"allow"`.
5. **Keep the record.** Write proof records (`regulog_core.write_proof`, or `--persist` from the CLI) somewhere the user's compliance team can read, and tell the user where.
6. **Prove it works.** Run one call that should be blocked and one that should be released, with the user's or the sample rules, and show both real outputs. Before writing new tests, run their existing ones.
7. **Tell the user the limits**: the verdict is only as good as the rules and the facts; sample rules are illustrative; carveout packs are drafts with no legal review; nothing here is legal advice.
