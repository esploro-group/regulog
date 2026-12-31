"""The ``facts_from`` hook on ``ComplianceGate``, ``guard`` and ``RegulogToolGuard``."""

from pathlib import Path

import pytest
from regulog_integrations.base import ComplianceGate
from regulog_integrations.claude_sdk import RegulogToolGuard

PACK = (Path(__file__).resolve().parents[2]
        / "regulog-carveout" / "tests" / "fixtures" / "packs" / "regulog-fixture-s21")


def order_facts(tool_name, tool_input):
    """Facts under which the fixture pack blocks BTC and releases an authorised venue."""
    return {
        "comm.subject_matter": "sch1_paras_3_to_11",
        "comm.in_course_of_business": True,
        "comm.is_invitation_or_inducement": True,
        "communicator.is_authorised": tool_input["venue"] == "authorised",
        "exemption.claimed": False,
    }


def raising(tool_name, tool_input):
    raise KeyError("venue")


BAD_HOOKS = [raising, lambda name, args: None, lambda name, args: [("a", True)],
             lambda name, args: "comm.form"]


class Orders:
    def __init__(self):
        self.placed = []

    def place_order(self, instrument: str, venue: str = "authorised") -> str:
        self.placed.append(instrument)
        return "placed"


def carveout_verifier(monkeypatch):
    pytest.importorskip("carveout")
    regulog_carveout = pytest.importorskip("regulog_carveout")
    import regulog_carveout.verifier as module

    def no_extractors(*args, **kwargs):
        raise AssertionError("an extractor ran")

    verifier = regulog_carveout.CarveoutVerifier(PACK, extractors=[], require_approved=False)
    monkeypatch.setattr(module, "default_extractors", no_extractors)
    return verifier


@pytest.mark.parametrize("venue,verdict", [("elsewhere", "blocked"), ("authorised", "released")])
def test_guard_decides_from_the_hooks_facts(monkeypatch, venue, verdict):
    orders = Orders()
    gate = ComplianceGate(verifier=carveout_verifier(monkeypatch), facts_from=order_facts)
    gate.guard(orders.place_order)("BTC", venue)

    payload = gate.decisions[-1]
    assert payload["verdict"] == verdict
    assert orders.placed == (["BTC"] if verdict == "released" else [])
    facts = payload["carveout"]["facts"]
    assert {f["source"] for f in facts["supplied"].values()} == {"call"}
    assert facts["extracted"] == {}


@pytest.mark.asyncio
async def test_tool_guard_decides_from_the_hooks_facts(monkeypatch):
    gate = ComplianceGate(verifier=carveout_verifier(monkeypatch))
    guard = RegulogToolGuard(gate=gate, facts_from=order_facts)
    out = await guard({"tool_name": "place_order", "tool_input": {"venue": "elsewhere"}},
                      "t1", None)

    assert out["hookSpecificOutput"]["permissionDecision"] == "deny"
    assert gate.decisions[-1]["verdict"] == "blocked"
    supplied = gate.decisions[-1]["carveout"]["facts"]["supplied"]
    assert supplied["communicator.is_authorised"]["source"] == "call"


class Result:
    compliant = True
    verdict = "released"
    violations = []
    regulations_cited = []
    proof_id = "REGULOG-test"


class FactsVerifier:
    def __init__(self):
        self.calls = []

    async def verify(self, scenario, client_profile=None, regulations=None, *, facts=None):
        self.calls.append(facts)
        return Result()


class NoFactsVerifier:
    async def verify(self, scenario, client_profile=None, regulations=None):
        return Result()


def test_hook_gets_the_name_and_arguments_and_guard_overrides_the_gate():
    seen = []

    def hook(tool_name, tool_input):
        seen.append((tool_name, tool_input))
        return {"from": "guard"}

    verifier = FactsVerifier()
    gate = ComplianceGate(verifier=verifier, facts_from=lambda name, args: {"from": "gate"})
    gate.guard(facts_from=hook)(Orders().place_order)("BTC")

    assert seen == [("place_order", {"instrument": "BTC", "venue": "authorised"})]
    assert verifier.calls == [{"from": "guard"}]


@pytest.mark.asyncio
async def test_tool_guard_falls_back_to_the_gates_hook():
    verifier = FactsVerifier()
    gate = ComplianceGate(verifier=verifier, facts_from=lambda name, args: {"tool": name})
    await RegulogToolGuard(gate=gate)({"tool_name": "place_order", "tool_input": {}}, "t1", None)

    assert verifier.calls == [{"tool": "place_order"}]


@pytest.mark.asyncio
async def test_verifier_without_facts_ignores_them():
    orders = Orders()
    gate = ComplianceGate(verifier=NoFactsVerifier(), facts_from=lambda name, args: {"a": True})

    assert gate.guard(orders.place_order)("BTC") == "placed"
    out = await RegulogToolGuard(gate=gate)({"tool_name": "x", "tool_input": {}}, "t1", None)
    assert "permissionDecision" not in out["hookSpecificOutput"]


@pytest.mark.asyncio
async def test_no_hook_passes_no_facts():
    orders = Orders()
    verifier = FactsVerifier()
    gate = ComplianceGate(verifier=verifier)

    assert gate.guard(orders.place_order)("BTC") == "placed"
    await RegulogToolGuard(gate=gate)({"tool_name": "x", "tool_input": {}}, "t1", None)
    assert verifier.calls == [None, None]


@pytest.mark.parametrize("hook", BAD_HOOKS)
def test_guard_fails_closed_on_a_bad_hook(hook):
    orders = Orders()
    verifier = FactsVerifier()
    records = []
    gate = ComplianceGate(verifier=verifier, facts_from=hook, on_decision=records.append)

    assert "was not run" in gate.guard(orders.place_order)("BTC")
    assert orders.placed == [] and verifier.calls == []
    assert gate.decisions[-1]["verdict"] == "escalated"
    assert len(records) == 1


@pytest.mark.asyncio
@pytest.mark.parametrize("hook", BAD_HOOKS)
async def test_async_guard_fails_closed_on_a_bad_hook(hook):
    ran = []

    async def place_order(instrument: str) -> str:
        ran.append(instrument)
        return "placed"

    gate = ComplianceGate(verifier=FactsVerifier(), facts_from=hook)

    assert "was not run" in await gate.guard(place_order)("BTC")
    assert ran == []


@pytest.mark.asyncio
@pytest.mark.parametrize("hook", BAD_HOOKS)
async def test_tool_guard_fails_closed_on_a_bad_hook(hook):
    verifier = FactsVerifier()
    guard = RegulogToolGuard(gate=ComplianceGate(verifier=verifier), facts_from=hook)
    out = await guard({"tool_name": "place_order", "tool_input": {}}, "t1", None)

    assert out["hookSpecificOutput"]["permissionDecision"] == "deny"
    assert verifier.calls == []
