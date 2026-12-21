---
name: response-grounding
description: Write a client-facing reply that uses only the proof result, so every claim cites a regulation ID or proof element. Use when the regulog agent has a verified compliance result and needs to explain to the user why an investment is or is not allowed.
---

# response-grounding

Generate a natural language response that is strictly grounded in proof elements.

## Description

Accepts `compliant`, `violations`, and `scenario`, then templates a client-facing response using only proof data. Ensures every claim traces back to a specific regulation ID or proof element.

## Invocation

The agent invokes this skill as the final step before replying to the user.

### Example queries

- "Generate a grounded response explaining why this investment is non-compliant."
- "Draft a reply to the client citing the specific regulations violated."

## Parameters

| Name | Type | Required | Description |
|------|------|----------|-------------|
| compliant | bool | yes | Whether the scenario is compliant |
| violations | list | yes | List of violation objects |
| regulations_cited | list | yes | List of regulation IDs |
| proof_id | str | yes | Proof identifier |

## Returns

```json
{
  "response": "I cannot recommend this investment. [COBS_9_2_1R] ... Proof ID: REGULOG-001"
}
```
