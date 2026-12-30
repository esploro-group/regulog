"""Tests for ``regulog_core.provenance``."""

from __future__ import annotations

import copy
import hashlib
import json
import pathlib
import re

import pytest

from regulog_core import (
    Fact,
    Rule,
    content_hash_rule_pack,
    make_proof_record,
    read_proof,
    record_sha256,
    verify_chain,
    verify_record,
    write_proof,
)
from regulog_core.provenance import ZERO_RECORD_SHA256, new_proof_id


SAMPLE_REGS = [
    {"id": "X1", "title": "X", "text": "...", "domain": "fs",
     "rule_type": "mandatory", "authority": "FCA"},
]


class TestRulePackHashing:
    def test_hash_is_stable_across_calls(self):
        a = content_hash_rule_pack(regulations=SAMPLE_REGS)
        b = content_hash_rule_pack(regulations=SAMPLE_REGS)
        assert a == b
        assert len(a) == 64  # SHA-256 hex

    def test_hash_changes_on_regulation_change(self):
        a = content_hash_rule_pack(regulations=SAMPLE_REGS)
        b = content_hash_rule_pack(regulations=[{**SAMPLE_REGS[0], "text": "different"}])
        assert a != b

    def test_hash_changes_on_rule_change(self):
        rules_a = [Rule(head=Fact("v", ("X",)), body=[Fact("a", ())], source="X1")]
        rules_b = [Rule(head=Fact("v", ("X",)), body=[Fact("b", ())], source="X1")]
        ha = content_hash_rule_pack(regulations=SAMPLE_REGS, rules=rules_a)
        hb = content_hash_rule_pack(regulations=SAMPLE_REGS, rules=rules_b)
        assert ha != hb

    def test_hash_dict_key_order_insensitive(self):
        regs_a = [{"id": "X1", "title": "T", "text": "..."}]
        regs_b = [{"text": "...", "title": "T", "id": "X1"}]
        assert content_hash_rule_pack(regulations=regs_a) == content_hash_rule_pack(regulations=regs_b)


class TestProofRecord:
    def test_make_proof_record_minimal(self):
        rec = make_proof_record(
            inputs={"client": {"id": "C1"}},
            verdict={"compliant": True, "violations": []},
            rule_pack_digests={"uk_fca": "abc123"},
        )
        assert rec["proof_id"].startswith("REGULOG-")
        assert rec["regulog_version"] == "0.3.0"
        assert rec["inputs"]["client"]["id"] == "C1"
        assert rec["rule_pack_digests"]["uk_fca"] == "abc123"

    def test_record_round_trip_via_disk(self, tmp_path):
        rec = make_proof_record(
            inputs={"x": 1},
            verdict={"compliant": False, "violations": [{"predicate": "p"}]},
            rule_pack_digests={"pack": "xyz"},
        )
        path = write_proof(rec, tmp_path)
        assert path.exists()
        round = read_proof(path)
        assert round["proof_id"] == rec["proof_id"]
        assert round["verdict"]["compliant"] is False

    def test_explicit_proof_id_is_honoured(self):
        rec = make_proof_record(
            inputs={},
            verdict={},
            rule_pack_digests={},
            proof_id="CUSTOM-001",
        )
        assert rec["proof_id"] == "CUSTOM-001"


class TestRecordSha256:
    def _written(self, tmp_path):
        rec = make_proof_record(
            inputs={"scenario": "Buy Bitcoin, get £50", "client": {"is_retail": True},
                    "tags": ("a", "b")},
            verdict={"compliant": False, "violations": [{"predicate": "p", "args": ["C"]}]},
            rule_pack_digests={"resolved": "0" * 64},
        )
        return rec, read_proof(write_proof(rec, tmp_path))

    def test_new_records_carry_the_hash(self, tmp_path):
        rec, stored = self._written(tmp_path)
        assert rec["record_sha256"] == stored["record_sha256"]  # set on the caller's record too
        assert len(stored["record_sha256"]) == 64
        assert stored["record_sha256"] == record_sha256(stored)
        assert verify_record(stored) is True
        assert stored["proof_id"] == rec["proof_id"]

    def test_hash_is_sha256_of_canonical_json_without_the_field(self, tmp_path):
        _, stored = self._written(tmp_path)
        body = {k: v for k, v in stored.items() if k != "record_sha256"}
        canonical = json.dumps(body, sort_keys=True, separators=(",", ":"), ensure_ascii=False)
        assert stored["record_sha256"] == hashlib.sha256(canonical.encode("utf-8")).hexdigest()

    def test_editing_any_field_fails(self, tmp_path):
        _, stored = self._written(tmp_path)
        for key in [k for k in stored if k != "record_sha256"]:
            edited = copy.deepcopy(stored)
            edited[key] = "edited"
            assert verify_record(edited) is False, key
        nested = copy.deepcopy(stored)
        nested["verdict"]["compliant"] = True
        assert verify_record(nested) is False
        added = copy.deepcopy(stored)
        added["extra"] = 1
        assert verify_record(added) is False
        bad_hash = copy.deepcopy(stored)
        bad_hash["record_sha256"] = None
        assert verify_record(bad_hash) is False

    def test_records_without_a_hash_report_no_hash(self, tmp_path):
        _, stored = self._written(tmp_path)
        del stored["record_sha256"]
        assert verify_record(stored) is None

    def test_rewriting_a_record_reseals_it(self, tmp_path):
        _, stored = self._written(tmp_path)
        stored["record_sha256"] = "stale"
        again = read_proof(write_proof(stored, tmp_path / "again"))
        assert verify_record(again) is True

    def test_proof_id_format_unchanged(self):
        assert re.fullmatch(r"REGULOG-\d{8}-\d{6}-[0-9a-f]{8}", new_proof_id())


def _chain(tmp_path, *, count=5, seqs=None, genesis=ZERO_RECORD_SHA256, stamp=None):
    records = []
    prev = genesis
    for i in range(count):
        rec = make_proof_record(
            inputs={"i": i},
            verdict={"ok": True},
            rule_pack_digests={"p": "a" * 64},
            proof_id=f"CHAIN-{i + 1}",
        )
        rec["prev_record_sha256"] = prev
        rec["seq"] = seqs[i] if seqs is not None else i
        if stamp is not None:
            rec["evaluated_at"] = stamp
        path = write_proof(rec, tmp_path)
        stored = read_proof(path)
        records.append(stored)
        prev = stored["record_sha256"]
    return records


class TestVerifyChain:
    def test_five_chained_records_are_valid(self, tmp_path):
        records = _chain(tmp_path)
        result = verify_chain(records, order_by="seq")
        assert result["status"] == "valid"
        assert result["valid"] is True
        assert result["intact"] is True
        assert result["summary"] == {
            "total": 5, "valid": 5, "tampered": 0, "no_hash": 0, "invalid": 0,
        }
        assert [entry["proof_id"] for entry in result["records"]] == [
            f"CHAIN-{i}" for i in range(1, 6)
        ]

    def test_default_order_uses_seq_when_present(self, tmp_path):
        records = _chain(tmp_path, stamp="2026-01-01T00:00:00+00:00")
        assert verify_chain(records)["order_by"] == "seq"
        assert verify_chain(records)["status"] == "valid"

    def test_default_order_falls_back_to_evaluated_at(self, tmp_path):
        records = []
        prev = ZERO_RECORD_SHA256
        for i in range(3):
            rec = make_proof_record(
                inputs={"i": i}, verdict={}, rule_pack_digests={}, proof_id=f"NO-SEQ-{i}"
            )
            rec["evaluated_at"] = f"2026-01-01T00:00:0{i}+00:00"
            rec["prev_record_sha256"] = prev
            stored = read_proof(write_proof(rec, tmp_path))
            records.append(stored)
            prev = stored["record_sha256"]
        shuffled = [records[2], records[0], records[1]]
        result = verify_chain(shuffled)
        assert result["order_by"] == "evaluated_at"
        assert result["status"] == "valid"
        assert [r["proof_id"] for r in result["records"]] == [
            "NO-SEQ-0", "NO-SEQ-1", "NO-SEQ-2",
        ]

    def test_deleting_middle_record_is_missing_link(self, tmp_path):
        records = _chain(tmp_path)
        result = verify_chain([r for r in records if r["proof_id"] != "CHAIN-3"], order_by="seq")
        assert result["status"] == "tampered"
        assert result["reason"] == "missing link"
        assert result["proof_id"] == "CHAIN-4"
        assert "CHAIN-4" in result["error"]

    def test_editing_a_record_is_edited(self, tmp_path):
        records = _chain(tmp_path)
        records[2]["verdict"]["ok"] = False
        result = verify_chain(records, order_by="seq")
        assert result["status"] == "tampered"
        assert result["reason"] == "edited"
        assert result["proof_id"] == "CHAIN-3"

    def test_out_of_order_records_are_named(self, tmp_path):
        records = _chain(tmp_path, seqs=[1, 3, 2, 4, 5])
        result = verify_chain(records, order_by="seq")
        assert result["status"] == "tampered"
        assert result["reason"] == "out of order"
        assert result["proof_id"] == "CHAIN-3"
        assert result["index"] == 1

    def test_genesis_mismatch_is_tampered(self, tmp_path):
        records = _chain(tmp_path, genesis="f" * 64)
        result = verify_chain(records, order_by="seq")
        assert result["status"] == "tampered"
        assert result["reason"] == "genesis mismatch"
        assert result["proof_id"] == "CHAIN-1"

    def test_custom_genesis_matches(self, tmp_path):
        genesis = "a" * 64
        records = _chain(tmp_path, genesis=genesis)
        good = verify_chain(records, order_by="seq", genesis=genesis)
        assert good["status"] == "valid"
        bad = verify_chain(records, order_by="seq", genesis="b" * 64)
        assert bad["status"] == "tampered"
        assert bad["reason"] == "genesis mismatch"

    def test_last_record_without_hash_is_invalid(self, tmp_path):
        records = _chain(tmp_path, count=3)
        del records[-1]["record_sha256"]
        result = verify_chain(records, order_by="seq")
        assert result["status"] == "invalid"
        assert result["reason"] == "no record_sha256"
        assert result["proof_id"] == "CHAIN-3"
        assert "no record_sha256" in result["error"]

    def test_duplicate_order_value_is_ambiguous(self, tmp_path):
        records = _chain(tmp_path, count=3)
        records[1]["seq"] = 0
        result = verify_chain(records, order_by="seq")
        assert result["status"] == "invalid"
        assert result["reason"] == "ambiguous order"
        assert "CHAIN-1" in result["error"] and "CHAIN-2" in result["error"]
        assert [r["reason"] for r in result["records"]] == [
            "ambiguous order", "ambiguous order", None,
        ]

    def test_missing_prev_hash_is_invalid(self, tmp_path):
        records = _chain(tmp_path, count=3)
        del records[1]["prev_record_sha256"]
        result = verify_chain(records, order_by="seq")
        assert result["status"] == "invalid"
        assert result["reason"] == "missing prev_record_sha256"
        assert "CHAIN-2" in result["error"]

    def test_missing_order_field_is_invalid(self, tmp_path):
        records = _chain(tmp_path, count=3)
        result = verify_chain(records, order_by="not_a_field")
        assert result["status"] == "invalid"
        assert "not_a_field" in result["error"]

    def test_zero_genesis_is_accepted_with_another_expected_genesis(self, tmp_path):
        records = _chain(tmp_path, count=2)
        assert verify_chain(records, order_by="seq")["status"] == "valid"
        assert verify_chain(records, order_by="seq", genesis="a" * 64)["status"] == "valid"

    def test_rust_written_fixtures_extend_to_a_valid_chain(self, tmp_path):
        fixture_dir = pathlib.Path(__file__).parent / "fixtures" / "mpl" / "rust-written"
        sources = [json.loads(p.read_text()) for p in sorted(fixture_dir.glob("*.json"))]
        assert len(sources) == 7
        for source in sources:
            assert verify_record(source) is True
        chain_dir = tmp_path / "chain"
        prev = ZERO_RECORD_SHA256
        chained = []
        for index, source in enumerate(sources):
            rec = copy.deepcopy(source)
            rec["seq"] = index + 1
            rec["prev_record_sha256"] = prev
            stored = read_proof(write_proof(rec, chain_dir))
            chained.append(stored)
            prev = stored["record_sha256"]
        assert verify_chain(chained)["status"] == "valid"
