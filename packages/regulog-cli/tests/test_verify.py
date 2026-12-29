"""``regulog verify`` exit codes + JSON shape."""

from __future__ import annotations

import json
from pathlib import Path

from typer.testing import CliRunner

from regulog_cli.app import app


def _write_rules(tmp_path: Path, regulations: list[dict]) -> Path:
    p = tmp_path / "regs.json"
    p.write_text(json.dumps(regulations))
    return p


def test_verify_compliant_returns_zero(
    runner: CliRunner, tmp_path: Path, sample_regulations: list[dict]
) -> None:
    rules_file = _write_rules(tmp_path, sample_regulations)
    result = runner.invoke(
        app,
        [
            "verify",
            "--client",
            json.dumps({"knowledge_score": 5, "is_retail": False}),
            "--scenario",
            "Diversified equity fund recommendation",
            "--rules-file",
            str(rules_file),
            "--json",
        ],
    )
    assert result.exit_code == 0, result.stdout + (result.stderr or "")
    payload = json.loads(result.stdout)
    assert payload["compliant"] is True


def test_verify_non_compliant_returns_one(
    runner: CliRunner, tmp_path: Path, sample_regulations: list[dict]
) -> None:
    rules_file = _write_rules(tmp_path, sample_regulations)
    result = runner.invoke(
        app,
        [
            "verify",
            "--client",
            json.dumps({"knowledge_score": 1, "is_retail": True}),
            "--scenario",
            "I want to invest £50,000 in Bitcoin",
            "--rules-file",
            str(rules_file),
            "--json",
        ],
    )
    assert result.exit_code == 1, result.stdout + (result.stderr or "")
    payload = json.loads(result.stdout)
    assert payload["compliant"] is False
    assert len(payload["violations"]) > 0


def test_verify_json_shape(
    runner: CliRunner, tmp_path: Path, sample_regulations: list[dict]
) -> None:
    rules_file = _write_rules(tmp_path, sample_regulations)
    result = runner.invoke(
        app,
        [
            "verify",
            "--client",
            json.dumps({"knowledge_score": 4, "is_retail": False}),
            "--scenario",
            "Government bond purchase",
            "--rules-file",
            str(rules_file),
            "--json",
        ],
    )
    assert result.exit_code == 0
    payload = json.loads(result.stdout)
    for key in ("compliant", "violations", "regulations_cited", "proof_id"):
        assert key in payload


def test_verify_table_output(
    runner: CliRunner, tmp_path: Path, sample_regulations: list[dict]
) -> None:
    rules_file = _write_rules(tmp_path, sample_regulations)
    result = runner.invoke(
        app,
        [
            "verify",
            "--client",
            json.dumps({"knowledge_score": 5, "is_retail": False}),
            "--scenario",
            "Equity fund",
            "--rules-file",
            str(rules_file),
        ],
    )
    assert result.exit_code == 0
    assert "compliant" in result.stdout


def test_verify_invalid_client_json_returns_two(runner: CliRunner) -> None:
    result = runner.invoke(
        app,
        [
            "verify",
            "--client",
            "not-json",
            "--scenario",
            "anything",
        ],
    )
    assert result.exit_code == 2


def test_verify_missing_rules_file_returns_two(runner: CliRunner, tmp_path: Path) -> None:
    missing = tmp_path / "does-not-exist.json"
    result = runner.invoke(
        app,
        [
            "verify",
            "--client",
            json.dumps({"knowledge_score": 3}),
            "--scenario",
            "test",
            "--rules-file",
            str(missing),
        ],
    )
    # Typer's validation of exists=True is not set so we land in handler with a
    # ValueError -> exit 2 from our policy.
    assert result.exit_code == 2


def test_verify_persist_writes_proof(
    runner: CliRunner, tmp_path: Path, sample_regulations: list[dict]
) -> None:
    rules_file = _write_rules(tmp_path, sample_regulations)
    persist_dir = tmp_path / "proofs"
    result = runner.invoke(
        app,
        [
            "verify",
            "--client",
            json.dumps({"knowledge_score": 5, "is_retail": False}),
            "--scenario",
            "Equity fund",
            "--rules-file",
            str(rules_file),
            "--persist",
            str(persist_dir),
            "--json",
        ],
    )
    assert result.exit_code == 0
    proofs = list(persist_dir.glob("*.json"))
    assert len(proofs) == 1
    record = json.loads(proofs[0].read_text())
    assert "proof_id" in record
    assert "verdict" in record


def test_local_facts_missing_model_is_input_error(runner: CliRunner, monkeypatch) -> None:
    import pytest

    pytest.importorskip("carveout")
    pytest.importorskip("regulog_carveout")
    monkeypatch.setenv("OPENAI_BASE_URL", "http://127.0.0.1:11434/v1")
    monkeypatch.delenv("OPENAI_API_KEY", raising=False)
    monkeypatch.delenv("REGULOG_LLM_MODEL", raising=False)
    result = runner.invoke(app, [
        "verify", "--rules-pack", "carveout:uk-financial-promotion",
        "--scenario", "Example", "--llm-facts",
    ])
    assert result.exit_code == 2
    assert "REGULOG_LLM_MODEL" in (result.stdout + (result.stderr or ""))
    assert "Traceback" not in (result.stdout + (result.stderr or ""))
