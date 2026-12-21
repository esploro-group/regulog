---
name: compliance-proof-generator
description: Generate Datalog and Squirrel proof code that shows whether an investment scenario complies with the retrieved regulations, and check its syntax. Use when the regulog agent has a scenario, a client profile and the applicable regulations and needs a machine-checkable compliance proof before running it.
---

# compliance-proof-generator

Generate formal Datalog and Squirrel code that proves compliance or non-compliance for a given scenario.

## Description

Accepts `scenario`, `client_profile`, and `regulations`, then generates machine-readable proof code using an LLM (Ollama Cloud). The generated code is validated for syntax before being returned.

## Invocation

The agent invokes this skill after retrieving regulations and before executing verification.

### Example queries

- "Generate a compliance proof for a retail client investing in crypto with knowledge score 2/5."
- "Create a Datalog program that checks suitability for this scenario."

## Parameters

| Name | Type | Required | Description |
|------|------|----------|-------------|
| scenario | str | yes | Natural language description of the investment scenario |
| client_profile | dict | yes | Client knowledge, assets, age, risk tolerance |
| regulations | list | yes | List of retrieved regulation objects |

## Returns

```json
{
  "datalog_code": "client_profile(2, 50000, 25, low, retail).\nviolation(X) :- ...",
  "squirrel_code": "audit_check(...)",
  "proof_id": "REGULOG-2026-04-28-001"
}
```

## Tools used

- `OllamaAdapter.generate()`
