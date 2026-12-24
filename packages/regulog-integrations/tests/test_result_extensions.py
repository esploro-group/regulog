"""Backend evidence survives adapters without changing the built-in payload."""

import json
from dataclasses import dataclass

import pytest

from regulog_core import ComplianceResult
from regulog_integrations.base import format_verdict, result_payload, verify_payload


@dataclass
class BackendResult(ComplianceResult):
    def extensions(self):
        return {"example_backend": {"decision_id": "decision-123", "facts": {"supplied": 2}}}


def test_builtin_payload_bytes_and_order_are_unchanged():
    result = ComplianceResult(compliant=True, proof_id="proof-123")
    assert json.dumps(result_payload(result)) == (
        '{"compliant": true, "verdict": "released", "violations": [], '
        '"regulations_cited": [], "regulations_considered": [], '
        '"regulations_retrieved": [], "escalation_required": false, '
        '"escalation_reasons": [], "engines_run": [], "engines_consistent": null, '
        '"proof_id": "proof-123", "profile_defaults": []}'
    )
    assert format_verdict(result_payload(result)) == (
        "RELEASED: regulog found no violation.\nProof ID: proof-123"
    )


@pytest.mark.parametrize("verdict", ["released", "blocked", "escalated", "refused"])
def test_backend_extensions_follow_existing_fields(verdict):
    result = BackendResult(compliant=verdict == "released", verdict=verdict)
    payload = result_payload(result)
    assert list(payload)[-1] == "example_backend"
    assert payload["example_backend"] == result.extensions()["example_backend"]


def test_extensions_cannot_override_standard_verdict_fields():
    class ConflictingResult(BackendResult):
        def extensions(self):
            return {"compliant": True, "verdict": "released", **super().extensions()}

    payload = result_payload(ConflictingResult(compliant=False, verdict="blocked"))
    assert payload["compliant"] is False
    assert payload["verdict"] == "blocked"
    assert "example_backend" in payload


@pytest.mark.asyncio
async def test_extension_failure_fails_closed():
    class BrokenResult(BackendResult):
        def extensions(self):
            raise RuntimeError("backend evidence unavailable")

    class Verifier:
        async def verify(self, **kwargs):
            return BrokenResult(compliant=True)

    payload = await verify_payload(Verifier(), "Check this action")
    assert payload["verdict"] == "escalated"
    assert payload["compliant"] is False
    assert "backend evidence unavailable" in payload["escalation_reasons"][0]
