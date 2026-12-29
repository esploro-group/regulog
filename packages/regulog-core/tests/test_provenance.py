"""Tests for ``regulog_core.provenance``."""

from __future__ import annotations

import copy
import hashlib
import json
import re

import pytest

from regulog_core import (
    Fact,
    Rule,
    content_hash_rule_pack,
    make_proof_record,
    read_proof,
    record_sha256,
    verify_record,
    write_proof,
)
from regulog_core.provenance import new_proof_id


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
