"""RegulogAdkPlugin's hook on its own, with a fake verifier (no model or network)."""

import json
from types import SimpleNamespace

import pytest

pytest.importorskip("google.adk")

import regulog_integrations
from regulog_integrations.adk import RegulogAdkPlugin
from regulog_integrations.base import ComplianceGate

pytestmark = pytest.mark.asyncio

ARGS = {"product": "Bitcoin", "amount": 50000}


class FakeVerifier:
    """Returns a fixed verdict and records what it was asked."""

    def __init__(self, verdict="released", compliant=None):
        self.verdict = verdict
        self.compliant = verdict == "released" if compliant is None else compliant
        self.calls = []

    async def verify(self, scenario, client_profile, regulations=None):
        self.calls.append((scenario, client_profile))
        blocked = self.verdict == "blocked"
        return SimpleNamespace(
            compliant=self.compliant,
            verdict=self.verdict,
            violations=[{"message": "no crypto", "regulation_ids": ["RULE_1"]}] if blocked else [],
            regulations_cited=["RULE_1"] if blocked else [],
            proof_id="REGULOG-TEST",
        )


def describe(name, args):
    return f"{name}: {args['product']}"


async def call(plugin, args=ARGS, name="place_order"):
    return await plugin.before_tool_callback(
        tool=SimpleNamespace(name=name), tool_args=args, tool_context=None
    )


async def test_exported_when_adk_is_installed():
    assert regulog_integrations.RegulogAdkPlugin is RegulogAdkPlugin
    assert "RegulogAdkPlugin" in regulog_integrations.__all__


async def test_released_returns_none():
    verifier = FakeVerifier()
    plugin = RegulogAdkPlugin(ComplianceGate(verifier), describe)
    assert await call(plugin) is None
    assert verifier.calls[0][0] == "place_order: Bitcoin"


async def test_blocked_returns_the_rule_and_proof_id():
    plugin = RegulogAdkPlugin(ComplianceGate(FakeVerifier("blocked")), describe)
    result = await call(plugin)
    assert set(result) == {"error", "regulog"}
    assert "BLOCKED" in result["error"]
    assert "[RULE_1]" in result["error"]
    assert "Proof ID: REGULOG-TEST" in result["error"]
    assert result["regulog"]["regulations_cited"] == ["RULE_1"]
    assert result["regulog"]["proof_id"] == "REGULOG-TEST"


@pytest.mark.parametrize("verdict, compliant", [
    ("escalated", False), ("refused", False), ("escalated", True), ("released", False),
])
async def test_only_an_explicit_release_runs(verdict, compliant):
    plugin = RegulogAdkPlugin(ComplianceGate(FakeVerifier(verdict, compliant)), describe)
    assert await call(plugin) is not None


@pytest.mark.parametrize("failure", ["describe", "check"])
async def test_exception_blocks_without_leaking_input(failure):
    def fail(*args):
        raise RuntimeError("private details")

    gate = ComplianceGate(FakeVerifier())
    if failure == "check":
        gate.acheck = fail
    result = await call(RegulogAdkPlugin(gate, fail if failure == "describe" else describe))
    assert "RuntimeError" in result["error"]
    assert "private details" not in json.dumps(result)
    assert result["regulog"]["verdict"] == "escalated"
    assert [d["verdict"] for d in gate.decisions] == ["escalated"]


async def test_gate_arguments_build_a_gate():
    verifier = FakeVerifier()
    rules = [{"id": "RULE_1", "text": "x"}]
    plugin = RegulogAdkPlugin(
        verifier=verifier, regulations=rules, client_profile={"knowledge_score": 2}
    )
    assert plugin.gate.verifier is verifier and plugin.gate.regulations is rules
    # The pinned profile wins over one in the call.
    await call(plugin, {**ARGS, "client_profile": {"knowledge_score": 5}})
    assert verifier.calls[0][1].knowledge_score == 2


async def test_gate_and_gate_arguments_conflict():
    with pytest.raises(ValueError, match="not both"):
        RegulogAdkPlugin(ComplianceGate(FakeVerifier()), regulations=[])


async def test_default_scenario():
    verifier = FakeVerifier()
    plugin = RegulogAdkPlugin(ComplianceGate(verifier))
    await call(plugin)
    await call(plugin, {"scenario": "Buy Bitcoin"})
    assert [scenario for scenario, _ in verifier.calls] == [
        f"place_order({json.dumps(ARGS, sort_keys=True)})", "Buy Bitcoin",
    ]


async def test_tools_limits_the_check():
    gate = ComplianceGate(FakeVerifier("blocked"))
    plugin = RegulogAdkPlugin(gate, describe, tools="place_order")
    assert await call(plugin, name="transfer_to_agent") is None
    assert gate.decisions == []
    assert await call(plugin) is not None
