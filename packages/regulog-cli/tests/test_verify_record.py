"""``regulog verify-record``: valid, tampered and pre-hash proof records."""

from __future__ import annotations

import json
from pathlib import Path

from typer.testing import CliRunner

from regulog_cli.app import app


def _persisted(runner: CliRunner, tmp_path: Path, sample_regulations: list[dict]) -> Path:
    rules_file = tmp_path / "regs.json"
    rules_file.write_text(json.dumps(sample_regulations))
    persist_dir = tmp_path / "proofs"
    result = runner.invoke(
        app,
        [
            "verify", "--client", json.dumps({"knowledge_score": 5, "is_retail": False}),
            "--scenario", "Equity fund", "--rules-file", str(rules_file),
            "--persist", str(persist_dir), "--json",
        ],
    )
    assert result.exit_code == 0
    (proof,) = persist_dir.glob("*.json")
    return proof


def _check(runner: CliRunner, path: Path) -> tuple[int, dict]:
    result = runner.invoke(app, ["verify-record", str(path), "--json"])
    return result.exit_code, json.loads(result.stdout)


def test_persisted_record_is_valid(runner, tmp_path, sample_regulations):
    proof = _persisted(runner, tmp_path, sample_regulations)
    code, payload = _check(runner, proof)
    assert code == 0
    assert payload["status"] == "valid"
    assert payload["intact"] is True
    assert payload["stored_record_sha256"] == payload["computed_record_sha256"]


def test_edited_record_exits_non_zero(runner, tmp_path, sample_regulations):
    proof = _persisted(runner, tmp_path, sample_regulations)
    record = json.loads(proof.read_text())
    record["verdict"]["compliant"] = not record["verdict"]["compliant"]
    proof.write_text(json.dumps(record, indent=2))
    code, payload = _check(runner, proof)
    assert code == 1
    assert payload["status"] == "tampered"
    assert payload["intact"] is False


def test_record_without_hash_is_reported_not_failed(runner, tmp_path, sample_regulations):
    proof = _persisted(runner, tmp_path, sample_regulations)
    record = json.loads(proof.read_text())
    del record["record_sha256"]
    proof.write_text(json.dumps(record, indent=2))
    code, payload = _check(runner, proof)
    assert code == 0
    assert payload["status"] == "no_hash"
    assert payload["intact"] is None


def test_text_output(runner, tmp_path, sample_regulations):
    proof = _persisted(runner, tmp_path, sample_regulations)
    result = runner.invoke(app, ["verify-record", str(proof)])
    assert result.exit_code == 0
    assert "valid" in result.stdout


def test_invalid_json_exits_2(runner, tmp_path):
    bad = tmp_path / "bad.json"
    bad.write_text("not json")
    assert runner.invoke(app, ["verify-record", str(bad)]).exit_code == 2
    bad.write_text("[1, 2]")
    assert runner.invoke(app, ["verify-record", str(bad)]).exit_code == 2
