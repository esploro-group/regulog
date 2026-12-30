"""``regulog verify-record``: valid, tampered and pre-hash proof records."""

from __future__ import annotations

import json
from pathlib import Path

import pytest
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


# Unmodified fixtures from esploro-group/mpl (MIT), dd308492ae539808878a53704102bba1d9b656cf,
# crates/mpl-protocol/tests/fixtures/regulog/{rust-written,python-written}.
MPL = Path(__file__).parent / "fixtures" / "mpl"
VALID = MPL / "MPL-fixture-interaction.json"
TAMPERED = MPL / "REGULOG-fixture-tampered.json"
NO_HASH = MPL / "REGULOG-fixture-nohash.json"


@pytest.mark.parametrize(
    "files, statuses, expected_code",
    [
        ([VALID, VALID], ["valid", "valid"], 0),
        ([VALID, NO_HASH], ["valid", "no_hash"], 0),
        ([VALID, TAMPERED, NO_HASH], ["valid", "tampered", "no_hash"], 1),
    ],
)
def test_directory_in_name_order(runner, tmp_path, files, statuses, expected_code):
    for i, source in reversed(list(enumerate(files))):
        (tmp_path / f"{i}.json").write_bytes(source.read_bytes())
    (tmp_path / "notes.txt").write_text("ignore")
    nested = tmp_path / "nested.json"
    nested.mkdir()
    (nested / "other.json").write_bytes(TAMPERED.read_bytes())

    summary = {
        "total": len(files),
        "valid": statuses.count("valid"),
        "tampered": statuses.count("tampered"),
        "no_hash": statuses.count("no_hash"),
        "invalid": 0,
    }
    text = runner.invoke(app, ["verify-record", str(tmp_path)])
    assert text.exit_code == expected_code
    assert text.stdout.splitlines() == [
        f"{i}.json: {status.replace('_', ' ')}" for i, status in enumerate(statuses)
    ] + [
        f"{len(files)} total: {summary['valid']} valid, {summary['tampered']} tampered, "
        f"{summary['no_hash']} no hash, 0 invalid"
    ]
    code, payload = _check(runner, tmp_path)
    assert code == expected_code
    assert payload["summary"] == summary
    assert [(r["file"], r["status"]) for r in payload["records"]] == [
        (f"{i}.json", status) for i, status in enumerate(statuses)
    ]


def test_bad_input_does_not_hide_later_records(runner, tmp_path):
    (tmp_path / "a.json").write_text("[")
    (tmp_path / "b.json").write_bytes(VALID.read_bytes())
    code, payload = _check(runner, tmp_path)
    assert code == 2
    assert [r["status"] for r in payload["records"]] == ["invalid", "valid"]
    assert payload["summary"]["invalid"] == 1
    (tmp_path / "c.json").write_bytes(TAMPERED.read_bytes())
    assert _check(runner, tmp_path)[0] == 1


def test_empty_directory_is_not_a_successful_check(runner, tmp_path):
    code, payload = _check(runner, tmp_path)
    assert code == 2
    assert payload["records"] == []
    assert payload["summary"]["total"] == 0


def test_single_mpl_file_keeps_original_output(runner):
    text = runner.invoke(app, ["verify-record", str(VALID)])
    assert text.exit_code == 0
    assert text.stdout.strip() == "valid: MPL-fixture-interaction matches its record_sha256"
    digest = json.loads(VALID.read_bytes())["record_sha256"]
    assert _check(runner, VALID) == (0, {
        "status": "valid",
        "intact": True,
        "proof_id": "MPL-fixture-interaction",
        "stored_record_sha256": digest,
        "computed_record_sha256": digest,
    })


RUST_WRITTEN = MPL / "rust-written"


def _write_chain(
    directory: Path, count: int = 5, with_seq: bool = True, seqs: list[int] | None = None
) -> list[Path]:
    from regulog_core import make_proof_record, read_proof, write_proof
    from regulog_core.provenance import ZERO_RECORD_SHA256

    directory.mkdir(parents=True, exist_ok=True)
    paths = []
    prev = ZERO_RECORD_SHA256
    for i in range(count):
        record = make_proof_record(
            inputs={"i": i},
            verdict={"ok": True},
            rule_pack_digests={"p": "a" * 64},
            proof_id=f"CHAIN-{i + 1}",
        )
        if seqs is not None:
            record["seq"] = seqs[i]
        elif with_seq:
            record["seq"] = i + 1
        record["evaluated_at"] = "2026-01-01T00:00:00+00:00"
        record["prev_record_sha256"] = prev
        path = write_proof(record, directory)
        stored = read_proof(path)
        paths.append(path)
        prev = stored["record_sha256"]
    return paths


def _chain(runner: CliRunner, directory: Path, *args: str) -> tuple[int, dict]:
    result = runner.invoke(app, ["verify-record", str(directory), "--chain", "--json", *args])
    return result.exit_code, json.loads(result.stdout)


def test_chain_valid(runner, tmp_path):
    _write_chain(tmp_path)
    code, payload = _chain(runner, tmp_path)
    assert code == 0
    assert payload["status"] == "valid"
    assert payload["valid"] is True
    assert payload["summary"]["valid"] == 5
    assert [r["file"] for r in payload["records"]] == [f"CHAIN-{i}.json" for i in range(1, 6)]


def test_chain_text_valid(runner, tmp_path):
    _write_chain(tmp_path)
    result = runner.invoke(app, ["verify-record", str(tmp_path), "--chain"])
    assert result.exit_code == 0
    assert "valid" in result.stdout


def test_chain_deleting_third_names_next_record(runner, tmp_path):
    paths = _write_chain(tmp_path)
    paths[2].unlink()
    code, payload = _chain(runner, tmp_path)
    assert code == 1
    assert payload["status"] == "tampered"
    assert payload["reason"] == "missing link"
    assert payload["first_bad_record"]["file"] == "CHAIN-4.json"
    assert payload["first_bad_record"]["proof_id"] == "CHAIN-4"
    result = runner.invoke(app, ["verify-record", str(tmp_path), "--chain"])
    assert result.exit_code == 1
    assert "CHAIN-4.json" in result.stdout
    assert "missing link" in result.stdout


def test_chain_edited_record_is_named(runner, tmp_path):
    paths = _write_chain(tmp_path)
    record = json.loads(paths[2].read_text())
    record["verdict"]["ok"] = False
    paths[2].write_text(json.dumps(record))
    code, payload = _chain(runner, tmp_path)
    assert code == 1
    assert payload["reason"] == "edited"
    assert payload["file"] == "CHAIN-3.json"
    assert payload["first_bad_record"]["proof_id"] == "CHAIN-3"


def test_chain_out_of_order_records_are_named(runner, tmp_path):
    _write_chain(tmp_path, seqs=[1, 3, 2, 4, 5])
    code, payload = _chain(runner, tmp_path)
    assert code == 1
    assert payload["status"] == "tampered"
    assert payload["reason"] == "out of order"
    assert payload["file"] == "CHAIN-3.json"


def test_chain_genesis_mismatch_and_custom_genesis(runner, tmp_path):
    from regulog_core import make_proof_record, read_proof, write_proof

    record = make_proof_record(
        inputs={}, verdict={}, rule_pack_digests={}, proof_id="CUSTOM-1"
    )
    record["seq"] = 1
    record["prev_record_sha256"] = "f" * 64
    path = write_proof(record, tmp_path)
    assert path.exists()
    code, payload = _chain(runner, tmp_path)
    assert code == 1
    assert payload["reason"] == "genesis mismatch"
    code, payload = _chain(runner, tmp_path, "--genesis", "f" * 64)
    assert code == 0
    assert payload["status"] == "valid"


def test_chain_last_record_without_hash_is_invalid(runner, tmp_path):
    paths = _write_chain(tmp_path, count=3)
    last = paths[-1]
    record = json.loads(last.read_text())
    del record["record_sha256"]
    last.write_text(json.dumps(record))
    code, payload = _chain(runner, tmp_path)
    assert code == 2
    assert payload["status"] == "invalid"
    assert payload["reason"] == "no record_sha256"
    assert payload["file"] == "CHAIN-3.json"


def test_chain_duplicate_order_values_are_ambiguous(runner, tmp_path):
    paths = _write_chain(tmp_path, count=3)
    record = json.loads(paths[1].read_text())
    record["seq"] = 1
    from regulog_core import write_proof
    write_proof(record, tmp_path)
    code, payload = _chain(runner, tmp_path)
    assert code == 2
    assert payload["status"] == "invalid"
    assert payload["reason"] == "ambiguous order"
    assert "CHAIN-1.json" in payload["error"]
    assert "CHAIN-2.json" in payload["error"]


def test_chain_missing_prev_is_invalid_not_skipped(runner, tmp_path):
    _write_chain(tmp_path, count=2)
    path = tmp_path / "CHAIN-2.json"
    record = json.loads(path.read_text())
    del record["prev_record_sha256"]
    from regulog_core import write_proof
    write_proof(record, tmp_path)
    code, payload = _chain(runner, tmp_path)
    assert code == 2
    assert payload["status"] == "invalid"
    assert "CHAIN-2" in payload["error"]


def test_chain_order_by_option(runner, tmp_path):
    _write_chain(tmp_path, count=3)
    code, payload = _chain(runner, tmp_path, "--order-by", "seq")
    assert code == 0
    assert payload["order_by"] == "seq"
    code, payload = _chain(runner, tmp_path, "--order-by", "missing")
    assert code == 2
    assert payload["status"] == "invalid"


def test_chain_invalid_json_exits_2(runner, tmp_path):
    _write_chain(tmp_path, count=2)
    (tmp_path / "bad.json").write_text("{")
    result = runner.invoke(app, ["verify-record", str(tmp_path), "--chain", "--json"])
    assert result.exit_code == 2
    payload = json.loads(result.stdout)
    assert payload["status"] == "invalid"
    assert payload["file"] == "bad.json"


def test_chain_on_mpl_rust_written_fixtures(runner, tmp_path):
    from regulog_core import read_proof, write_proof
    from regulog_core.provenance import ZERO_RECORD_SHA256

    chain_dir = tmp_path / "chain"
    prev = ZERO_RECORD_SHA256
    for i, source in enumerate(sorted(RUST_WRITTEN.glob("*.json"))):
        record = json.loads(source.read_text())
        record["seq"] = i + 1
        record["prev_record_sha256"] = prev
        stored = read_proof(write_proof(record, chain_dir))
        prev = stored["record_sha256"]
    code, payload = _chain(runner, chain_dir, "--order-by", "seq")
    assert code == 0
    assert payload["summary"]["valid"] == 7
