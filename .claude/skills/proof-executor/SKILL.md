---
name: proof-executor
description: Run generated Datalog and Squirrel proof code against the client facts and return the violations, with both engines' results compared for consistency. Use when the regulog agent has generated a compliance proof and needs to verify it and get a compliant or non-compliant result.
---

# proof-executor

Execute generated compliance proof code and extract violations.

## Description

Accepts `datalog_code`, `squirrel_code`, and `facts`, then runs both the Datalog engine and the audit engine. Compares results for consistency. Returns `ComplianceVerificationResult`.

## Invocation

The agent invokes this skill after generating a proof to verify it against the facts.

### Example queries

- "Run this Datalog program against the client facts."
- "Execute the compliance proof and tell me if there are violations."

## Parameters

| Name | Type | Required | Description |
|------|------|----------|-------------|
| datalog_code | str | yes | Datalog program text |
| squirrel_code | str | no | Squirrel audit program text |
| facts | list | yes | List of ground facts as strings |

## Returns

```json
{
  "compliant": false,
  "violations": [
    {"predicate": "violation_crypto", "args": ["CLIENT"], "message": "..."}
  ],
  "engines_consistent": true,
  "verification_time_ms": 12
}
```

## Tools used

- `PythonDatalogBackend`
- `PythonAuditBackend` (fallback)
- `SouffleExecuteTool` (when Soufflé is installed)
- `SquirrelExecuteTool` (when Squirrel VM is installed)
