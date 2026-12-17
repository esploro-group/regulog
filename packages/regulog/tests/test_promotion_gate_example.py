"""Regression test for examples/finance/promotion_gate.py."""

from __future__ import annotations

import importlib.util
import sys
from pathlib import Path
from types import ModuleType

from rich.console import Console


def _load_promotion_gate() -> ModuleType:
    repo_root = Path(__file__).resolve().parents[3]
    module_path = repo_root / "examples" / "finance" / "promotion_gate.py"
    spec = importlib.util.spec_from_file_location("promotion_gate_example", module_path)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module
    spec.loader.exec_module(module)
    return module


def test_promotion_gate_blocks_d101_and_releases_d102(tmp_path: Path) -> None:
    module = _load_promotion_gate()
    drafts = {d.draft_id: d for d in module.DRAFTS}
    proof_dir = tmp_path / "proofs"
    proof_dir.mkdir()

    console_d101 = Console(record=True, width=120)
    released_d101 = module.gate(drafts["D-101"], console_d101, str(proof_dir))
    output_d101 = console_d101.export_text()

    assert released_d101 is False
    assert "FCA-COBS-4.12A/risk-warning" in output_d101
    assert "FCA-COBS-4.12A/no-incentives" in output_d101

    console_d102 = Console(record=True, width=120)
    released_d102 = module.gate(drafts["D-102"], console_d102, str(proof_dir))
    output_d102 = console_d102.export_text()

    assert released_d102 is True
    assert "RELEASED" in output_d102

    proof_files = list(proof_dir.glob("*.json"))

    assert len(proof_files) == 2
