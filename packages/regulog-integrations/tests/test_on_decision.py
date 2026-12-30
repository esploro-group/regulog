"""Tests for the ``on_decision(record)`` sink callback across gates and guards (issue #91)."""

from __future__ import annotations

from typing import Any, Dict, List

import pytest

from regulog_integrations.base import ComplianceBlocked, ComplianceGate
from regulog_integrations.claude_sdk import RegulogToolGuard


def test_sync_guard_calls_on_decision_for_allowed_and_blocked(regulations, book, e2e) -> None:
    records: List[Dict[str, Any]] = []
    seen_before_order: List[int] = []

    def tracking_order(product: str, amount: int) -> str:
        seen_before_order.append(len(records))
        return book.place_order(product, amount)

    gate = ComplianceGate(
        regulations=regulations,
        client_profile=e2e.NOVICE,
        on_decision=records.append,
    )
    place = gate.guard(tracking_order, describe=e2e.describe_order)

    place(**e2e.BLOCK)
    assert book.placed == []
    assert len(records) == 1
    assert records[0]["verdict"]["verdict"] == "blocked"
    assert records[0]["proof_id"] == gate.decisions[-1]["proof_id"]
    assert records[0]["inputs"]["scenario"] == e2e.describe_order(**e2e.BLOCK)
    assert "regulations" in records[0]["rule_pack_digests"]

    gate.client_profile = e2e.EXPERIENCED
    out = place(**e2e.RELEASE)
    assert out.startswith("ORDER PLACED")
    assert len(records) == 2
    assert seen_before_order == [2]  # callback ran before the guarded function
    assert records[1]["verdict"]["verdict"] == "released"
    assert records[1]["proof_id"] == gate.decisions[-1]["proof_id"]


@pytest.mark.asyncio
async def test_async_guard_and_per_guard_override(regulations, e2e) -> None:
    gate_records: List[Dict[str, Any]] = []
    guard_records: List[Dict[str, Any]] = []
    call_log: List[str] = []

    gate = ComplianceGate(
        regulations=regulations,
        client_profile=e2e.EXPERIENCED,
        on_decision=gate_records.append,
    )

    async def sink(record: Dict[str, Any]) -> None:
        guard_records.append(record)

    @gate.guard(describe=e2e.describe_order, on_decision=sink)
    async def place_async(product: str, amount: int) -> str:
        call_log.append(product)
        return f"ASYNC OK: {product}"

    res = await place_async(**e2e.RELEASE)
    assert res == "ASYNC OK: a global equity index fund"
    assert call_log == ["a global equity index fund"]
    assert gate_records == []  # per-guard sink overrides gate sink without double-firing
    assert len(guard_records) == 1
    assert guard_records[0]["verdict"]["verdict"] == "released"


def test_sync_guard_sink_exception_fails_closed(regulations, book, e2e) -> None:
    def failing_sink(_record: Dict[str, Any]) -> None:
        raise OSError("audit disk full")

    gate = ComplianceGate(
        regulations=regulations,
        client_profile=e2e.EXPERIENCED,
        on_decision=failing_sink,
    )
    place = gate.guard(book.place_order, describe=e2e.describe_order)

    out = place(**e2e.RELEASE)
    assert "ESCALATED" in out
    assert "decision sink failed" in out
    assert "audit disk full" in out
    assert book.placed == []
    assert gate.decisions[-1]["compliant"] is False
    assert gate.decisions[-1]["verdict"] == "escalated"
    assert "decision sink failed" in gate.decisions[-1]["escalation_reasons"][0]

    raise_gate = ComplianceGate(
        regulations=regulations,
        client_profile=e2e.EXPERIENCED,
        on_block="raise",
        on_decision=failing_sink,
    )
    with pytest.raises(ComplianceBlocked) as exc:
        raise_gate.guard(book.place_order, describe=e2e.describe_order)(**e2e.RELEASE)
    assert exc.value.payload["verdict"] == "escalated"
    assert raise_gate.decisions[-1]["verdict"] == "escalated"
    assert raise_gate.decisions[-1]["compliant"] is False
    assert book.placed == []


@pytest.mark.asyncio
async def test_async_guard_sink_exception_fails_closed(regulations, e2e) -> None:
    executed: List[str] = []

    def failing_sink(_record: Dict[str, Any]) -> None:
        raise RuntimeError("sink unavailable")

    gate = ComplianceGate(regulations=regulations, client_profile=e2e.EXPERIENCED)

    @gate.guard(describe=e2e.describe_order, on_decision=failing_sink)
    async def place_async(product: str, amount: int) -> str:
        executed.append(product)
        return "ok"

    out = await place_async(**e2e.RELEASE)
    assert "ESCALATED" in out
    assert "sink unavailable" in out
    assert executed == []
    assert gate.decisions[-1]["verdict"] == "escalated"
    assert gate.decisions[-1]["compliant"] is False


@pytest.mark.asyncio
async def test_claude_sdk_tool_guard_on_decision_and_fail_closed(regulations, e2e) -> None:
    records: List[Dict[str, Any]] = []
    gate = ComplianceGate(regulations=regulations, client_profile=e2e.NOVICE)
    guard = RegulogToolGuard(
        gate=gate,
        matcher="mcp__broker__place_order",
        describe=lambda name, args: e2e.describe_order(**args),
        on_decision=records.append,
    )

    denied = await guard(
        {"hook_event_name": "PreToolUse", "tool_name": "mcp__broker__place_order", "tool_input": e2e.BLOCK},
        "toolu_1",
        None,
    )
    assert denied["hookSpecificOutput"]["permissionDecision"] == "deny"
    assert len(records) == 1
    assert records[0]["verdict"]["verdict"] == "blocked"

    gate.client_profile = e2e.EXPERIENCED
    released = await guard(
        {"hook_event_name": "PreToolUse", "tool_name": "mcp__broker__place_order", "tool_input": e2e.RELEASE},
        "toolu_2",
        None,
    )
    assert "permissionDecision" not in released["hookSpecificOutput"]
    assert len(records) == 2
    assert records[1]["verdict"]["verdict"] == "released"

    def boom(_record: Dict[str, Any]) -> None:
        raise RuntimeError("audit chain down")

    failing_gate = ComplianceGate(regulations=regulations, client_profile=e2e.EXPERIENCED)
    failing_guard = RegulogToolGuard(
        gate=failing_gate,
        matcher="mcp__broker__place_order",
        describe=lambda name, args: e2e.describe_order(**args),
        on_decision=boom,
    )
    failed = await failing_guard(
        {"hook_event_name": "PreToolUse", "tool_name": "mcp__broker__place_order", "tool_input": e2e.RELEASE},
        "toolu_3",
        None,
    )
    assert failed["hookSpecificOutput"]["permissionDecision"] == "deny"
    assert "audit chain down" in failed["hookSpecificOutput"]["permissionDecisionReason"]
    assert failing_gate.decisions[-1]["verdict"] == "escalated"
    assert failing_gate.decisions[-1]["compliant"] is False


def test_carveout_result_dispatches_to_make_record(monkeypatch) -> None:
    import sys
    from types import ModuleType
    from dataclasses import dataclass, field
    from regulog_core import ComplianceResult

    @dataclass
    class FakeCarveoutResult(ComplianceResult):
        carveout: Dict[str, Any] = field(default_factory=dict)

        def extensions(self) -> Dict[str, Any]:
            return {"carveout": self.carveout}

    class FakeCarveoutVerifier:
        async def verify(self, **kwargs):
            return FakeCarveoutResult(
                compliant=False,
                verdict="blocked",
                proof_id="REGULOG-CARVEOUT-1",
                carveout={"pack": "uk-financial-promotion", "inputs": {"text": kwargs["scenario"]}},
            )

    called: List[Any] = []
    fake_proof = ModuleType("regulog_carveout.proof")

    def fake_make_record(result, *, scenario=None):
        called.append((result.proof_id, scenario))
        return {"proof_id": result.proof_id, "inputs": {"kind": "regulog.carveout/v1", "scenario": scenario}}

    fake_proof.make_record = fake_make_record  # type: ignore[attr-defined]
    fake_pkg = ModuleType("regulog_carveout")
    fake_pkg.proof = fake_proof  # type: ignore[attr-defined]
    monkeypatch.setitem(sys.modules, "regulog_carveout", fake_pkg)
    monkeypatch.setitem(sys.modules, "regulog_carveout.proof", fake_proof)

    records: List[Dict[str, Any]] = []
    gate = ComplianceGate(verifier=FakeCarveoutVerifier(), on_decision=records.append)
    out = gate.guard(lambda scenario: f"sent: {scenario}")("Buy crypto")
    assert "was not run" in out
    assert called == [("REGULOG-CARVEOUT-1", "Buy crypto")]
    assert len(records) == 1
    assert records[0]["inputs"]["kind"] == "regulog.carveout/v1"


def test_carveout_result_builds_carveout_proof_record() -> None:
    carveout = pytest.importorskip("regulog_carveout", reason="regulog-carveout not installed")
    records: List[Dict[str, Any]] = []
    verifier = carveout.CarveoutVerifier(pack="uk-financial-promotion")
    gate = ComplianceGate(
        verifier=verifier,
        client_profile={"is_retail": True},
        on_decision=records.append,
    )
    guarded = gate.guard(lambda scenario: f"sent: {scenario}")
    out = guarded("Buy Bitcoin with Acme Wealth this week.")
    assert "Action '<lambda>' was not run." in out
    assert len(records) == 1
    assert records[0]["inputs"]["kind"] == "regulog.carveout/v1"
