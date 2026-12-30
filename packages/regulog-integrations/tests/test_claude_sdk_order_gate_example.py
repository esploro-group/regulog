"""Regression tests for ``examples/finance/claude_sdk_order_gate.py``."""

from __future__ import annotations

import asyncio
import importlib.util
import json
from pathlib import Path

import pytest

pytest.importorskip("claude_agent_sdk", reason="claude-agent-sdk not installed")

from regulog_core import read_proof, verify_record

ROOT = Path(__file__).resolve().parents[3]
EXAMPLE = ROOT / "examples" / "finance" / "claude_sdk_order_gate.py"


def _load_example():
    spec = importlib.util.spec_from_file_location("claude_sdk_order_gate", EXAMPLE)
    assert spec and spec.loader
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def test_claude_sdk_order_gate_blocks_and_allows_with_verified_proofs(tmp_path: Path) -> None:
    mod = _load_example()
    results = asyncio.run(mod.run_demo(proof_dir=tmp_path))

    # Exactly one order executed: the compliant index fund order, never Bitcoin.
    assert len(results["placed_orders"]) == 1
    assert results["placed_orders"][0]["product"] == "a global equity index fund"
    assert results["placed_orders"][0]["amount"] == 15_000

    blocked = results["blocked"]
    assert blocked["allowed"] is False
    assert blocked["order_result"] is None
    assert blocked["verdict"]["verdict"] == "blocked"
    assert "COBS_22_2_1R" in blocked["verdict"]["regulations_cited"]
    assert blocked["proof_verified"] is True

    allowed = results["allowed"]
    assert allowed["allowed"] is True
    assert allowed["order_result"] == {
        "product": "a global equity index fund",
        "amount": 15_000,
        "status": "executed",
    }
    assert allowed["verdict"]["verdict"] == "released"
    assert allowed["proof_verified"] is True

    # Both proof artifacts exist on disk, verify cleanly, and detect tampering.
    for path in (blocked["proof_path"], allowed["proof_path"]):
        assert path.exists()
        record = read_proof(path)
        assert verify_record(record) is True

        tampered = json.loads(json.dumps(record))
        tampered["verdict"]["verdict"] = "released" if path == blocked["proof_path"] else "blocked"
        assert verify_record(tampered) is False


def test_claude_sdk_order_gate_main_exits_zero() -> None:
    mod = _load_example()
    assert mod.main() == 0
