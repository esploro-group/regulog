# Compliance Verification

Real-time compliance verification using regulog's dual-engine system.

---

## Overview

regulog evaluates scenarios against Datalog rule sets and returns the derivation behind each verdict, optionally with a human-readable audit trail. Verdicts are only as correct as the encoded rules and extracted facts.

```mermaid
graph TB
    A[Entity Data] --> B[RegulogEngine]
    B --> C[Souffle Engine]
    B --> D[Squirrel Engine]
    C --> E[Mathematical Proof]
    D --> F[Audit Trail]
    E --> G{Compare}
    F --> G
    G --> H[Verification Result]
```

---

## Model-backed controls

`regulog_core.llm_judge.LLMJudgeAssessor` escalates unusable model replies with a
`human_review_reason` beginning `judge reply unusable:`. Refusals, provider errors,
missing fields, missing clusters, invalid confidence scores and non-boolean
escalation flags cannot pass. Failed assessments contain no cluster scores and
use a conservative overall score of zero; this denotes unavailable evidence,
not a model finding of non-compliance. Each principle is assessed independently,
so a failed call does not stop the remaining checks. A valid score below the
principle's threshold always escalates, even if the model says `escalate: false`.

`regulog_llm.OpenAIProofGenerator` stops on a refusal with `ModelRefused`, retaining
the text in its `refusal` attribute. Missing, incomplete or unparseable content
raises `ModelResponseError`. Both inherit from `RuntimeError`; provider SDK
exceptions retain their original types so callers can distinguish retryable
transport failures from unusable output. Missing token usage does not invalidate
an otherwise usable proof.

## Basic Verification

```python
from regulog import RegulogEngine

async def verify():
    engine = RegulogEngine()
    await engine.initialize()

    result = await engine.verify_compliance(
        entity_data={
            "client_id": "CLIENT_001",
            "client_type": "retail",
            "knowledge_score": 4,
            "product": "equity_fund",
            "amount": 10000
        },
        rule_set_path="./rules/fca_suitability.srf"
    )

    return result
```

---

## Verification Result

The `VerificationResult` contains:

```python
result = await engine.verify_compliance(entity, rules)

# Basic outcome
print(f"ID: {result.verification_id}")
print(f"Compliant: {result.compliance_status}")
print(f"Time: {result.verification_time_ms}ms")

# Violations (if non-compliant)
for v in result.violations:
    print(f"Rule: {v['rule_id']}")
    print(f"Reason: {v['reason']}")

# Dual-engine outputs
print(result.formal_analysis)   # Datalog proof
print(result.business_audit)    # Squirrel trace
```

### Result Fields

| Field | Type | Description |
|-------|------|-------------|
| `verification_id` | str | Unique verification identifier |
| `compliance_status` | bool | True if compliant |
| `violations` | List[dict] | List of rule violations |
| `formal_analysis` | dict | Datalog derivation tree |
| `business_audit` | dict | Squirrel audit trail |
| `verification_time_ms` | int | Processing time |

---

## Mathematical Proof (Datalog)

The Souffle engine provides formal proofs:

```python
proof = result.formal_analysis

# Query that was evaluated
print(f"Query: {proof['query']}")

# Final result
print(f"Result: {proof['result']}")

# Derivation steps
for step in proof['derivation_steps']:
    print(f"Step {step['step_number']}: {step['predicate']}")
    print(f"  Bindings: {step['bindings']}")
    print(f"  Evaluation: {step['evaluation']}")
```

Example output:
```
Query: can_recommend("CLIENT_001", "crypto", 50000)
Result: False

Step 1: client_knowledge("CLIENT_001", "crypto", 2)
  Bindings: score=2
  Evaluation: Retrieved from facts

Step 2: knowledge_threshold("crypto", 4)
  Bindings: threshold=4
  Evaluation: Retrieved from rules

Step 3: inadequate_knowledge("CLIENT_001", "crypto")
  Bindings: 2 < 4
  Evaluation: TRUE (triggered)

Step 4: can_recommend("CLIENT_001", "crypto", 50000)
  Bindings: blocked by inadequate_knowledge
  Evaluation: FALSE
```

---

## Business Audit Trail (Squirrel)

The Squirrel engine provides human-readable traces:

```python
audit = result.business_audit

print(audit['formatted_output'])
```

Example output:
```
=== FCA COMPLIANCE VERIFICATION ===
Verification ID: REGULOG_20251110_115047_82eb28ff
Client: CLIENT_001 (Retail)
Product: Cryptocurrency
Amount: 50,000

STEP 1: Client Knowledge Assessment
  - Knowledge score for cryptocurrency: 2/5
  - Required threshold: 4/5
  - Reference: FCA COBS 10.2.1R
  - Status: FAIL

STEP 2: Investment Amount Assessment
  - Proposed amount: 50,000
  - Client liquid assets: 65,000
  - Proposed percentage: 77%
  - Maximum recommended: 20%
  - Status: FAIL

FINAL DECISION: NON-COMPLIANT
Violations: 2
Primary Reason: Insufficient product knowledge
Regulatory Reference: FCA COBS 10.2.1R
```

---

## Verification Context

Provide additional context for verification:

```python
result = await engine.verify_compliance(
    entity_data=entity,
    rule_set_path=rules,
    verification_context={
        "regulation_version": "2024.1",
        "jurisdiction": "UK",
        "timestamp": "2024-01-15T10:30:00Z",
        "verification_mode": "real-time",
        "include_recommendations": True
    }
)
```

### Context Options

| Option | Description |
|--------|-------------|
| `regulation_version` | Specific version of regulations |
| `jurisdiction` | Geographic jurisdiction |
| `timestamp` | Point-in-time verification |
| `verification_mode` | "real-time" or "batch" |
| `include_recommendations` | Include remediation suggestions |

---

## Handling Non-Compliance

When verification fails:

```python
if not result.compliance_status:
    print("Non-compliant. Issues found:")

    for violation in result.violations:
        print(f"\nViolation: {violation['rule_id']}")
        print(f"  Reason: {violation['reason']}")
        print(f"  Severity: {violation['severity']}")
        print(f"  Regulation: {violation['regulation_ref']}")

        # Remediation suggestions
        if 'remediation' in violation:
            print(f"  Suggested action: {violation['remediation']}")
```

---

## Batch Verification

Verify multiple entities:

```python
async def batch_verify(entities: list, rule_set_path: str):
    engine = RegulogEngine()
    await engine.initialize()
    await engine.load_rule_set(rule_set_path)

    results = []
    for entity in entities:
        result = await engine.verify_compliance(
            entity_data=entity,
            rule_set_path=rule_set_path
        )
        results.append(result)

    # Summary
    compliant = sum(1 for r in results if r.compliance_status)
    print(f"Results: {compliant}/{len(results)} compliant")

    return results
```

---

## Performance

regulog is optimized for real-time verification:

| Metric | Target | Typical |
|--------|--------|---------|
| Verification time | <10ms | 2-5ms |
| Rule set loading | <100ms | 50ms |
| Memory per rule set | <100MB | 20-50MB |

### Performance Configuration

```python
config = RegulogConfig(
    max_verification_time_ms=10,    # Timeout threshold
    search_timeout_ms=5,            # Vector search timeout
    max_search_results=100          # Limit search results
)

engine = RegulogEngine(config)
```

---

## Error Handling

```python
from regulog.exceptions import (
    VerificationError,
    RuleSetNotFoundError,
    EngineNotInitializedError,
    InconsistentEngineResultError
)

try:
    result = await engine.verify_compliance(entity, rules)
except RuleSetNotFoundError:
    print("Rule set file not found")
except EngineNotInitializedError:
    print("Call engine.initialize() first")
except InconsistentEngineResultError as e:
    print(f"Engines disagree: {e}")
    # Manual review required
except VerificationError as e:
    print(f"Verification failed: {e}")
```

---

## Audit Logging

All verifications are logged for compliance:

```python
# Verifications automatically logged
# Access logs via engine
logs = engine.get_verification_logs(
    start_date="2024-01-01",
    end_date="2024-01-31"
)

for log in logs:
    print(f"{log['timestamp']}: {log['verification_id']}")
    print(f"  Entity: {log['entity_id']}")
    print(f"  Result: {'PASS' if log['compliant'] else 'FAIL'}")
```

---

## Next Steps

- [Semantic Search](semantic-search.md) - Finding relevant regulations
- [RegulogEngine API](../components/regulog-engine.md) - Complete API reference
- [FCA Compliance Bot](../examples/fca-compliance-bot.md) - Full example
