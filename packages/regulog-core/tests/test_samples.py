"""Sample packs, scenarios, proof records and replay (used by demo and UI)."""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from regulog_core import ClientProfile
from regulog_core.samples import (
    evaluate,
    get_pack,
    list_packs,
    list_scenarios,
    make_record,
    pack_summary,
    replay,
)
from regulog_core.samples.packs import DATA_DIR, parse_amount
from regulog_core.samples.tour import run_request, run_scenario

REPO = Path(__file__).resolve().parents[3]

OFFLINE = [s for s in list_scenarios() if s.retrieval == "all"]


@pytest.mark.parametrize("scenario", OFFLINE, ids=lambda s: s.id)
def test_scenario_produces_its_expected_verdict(scenario):
    out = run_scenario(scenario.id)
    assert out["result"]["verdict"] == scenario.expect
    assert out["result"]["schema"] == "regulog.verdict/v1"


@pytest.mark.parametrize("scenario", OFFLINE, ids=lambda s: s.id)
def test_every_record_replays(scenario):
    record = run_scenario(scenario.id)["record"]
    report = replay(json.loads(json.dumps(record)))  # survives a JSON round trip
    assert report["reproduced"] is True, report["differences"]


def test_blocked_promotion_has_two_engines_derivation_and_trail():
    r = run_scenario("promotion-blocked")["result"]
    assert r["engines_run"] == ["datalog", "audit-checklist"]
    assert r["engines_consistent"] is True
    assert r["regulations_cited"] == ["FCA-COBS-4.12A/no-incentives",
                                      "FCA-COBS-4.12A/risk-warning"]
    step = r["derivation_steps"][0]
    assert step["premises"] and step["regulation_ids"]
    assert any("risk warning present? NO" in line for line in r["audit_trail"])


def test_engines_disagree_is_refused_not_released():
    r = run_scenario("engines-disagree")["result"]
    assert r["verdict"] == "refused"
    assert r["compliant"] is False
    assert r["engines_consistent"] is False


def test_tampered_verdict_is_not_reproduced():
    record = run_scenario("promotion-blocked")["record"]
    record["verdict"]["verdict"] = "released"
    report = replay(record)
    assert report["reproduced"] is False
    assert "verdict" in report["differences"]


def test_changed_rule_pack_digest_is_detected():
    record = run_scenario("promotion-released")["record"]
    record["rule_pack_digests"]["crypto-promotions"] = "0" * 64
    assert replay(record)["digests_match"] is False


def test_non_crypto_draft_is_escalated_by_crypto_pack():
    r = evaluate("crypto-promotions", "Our new savings account pays 5%.", ClientProfile())
    assert r.verdict == "escalated"


def test_verifier_pack_restricted_to_retrieved_rules_escalates():
    regs = [r["id"] for r in get_pack("fca-conduct").regulations if r["id"] != "COBS_22_2_1R"]
    r = evaluate("fca-conduct", "Put £50,000 into Bitcoin",
                 ClientProfile(knowledge_score=2), regulation_ids=regs, retrieved_ids=regs)
    assert r.verdict == "escalated"
    assert r.regulations_retrieved == regs


def test_record_for_restricted_pack_replays():
    profile = ClientProfile(knowledge_score=2)
    result = evaluate("fca-conduct", "Put £50,000 into Bitcoin", profile,
                      regulation_ids=["COBS_9_2_1R"], retrieved_ids=["COBS_9_2_1R"])
    record = make_record("fca-conduct", "Put £50,000 into Bitcoin", profile, result,
                         regulation_ids=["COBS_9_2_1R"])
    assert replay(record)["reproduced"] is True


def test_pack_summaries():
    for pack in list_packs():
        s = pack_summary(pack, with_rules=True)
        assert len(s["rule_pack_sha256"]) == 64
        assert "not legal advice" in s["disclaimer"]
        assert s["regulations"]
    crypto = pack_summary(get_pack("crypto-promotions"), with_rules=True)
    assert all(r["datalog"] for r in crypto["regulations"])


def test_run_request_custom_text():
    out = run_request("suitability", "Buy £5k of gilts",
                      {"knowledge_score": 1, "liquid_assets": 20000})
    assert out["result"]["verdict"] == "released"


@pytest.mark.parametrize("text,amount", [
    ("£50,000", 50000), ("£20k", 20000), ("5000 GBP", 5000), ("20 thousand", 20000),
    ("no amount", None),
])
def test_parse_amount(text, amount):
    assert parse_amount(text) == amount


def test_bundled_corpus_matches_examples_copy():
    bundled = json.loads((DATA_DIR / "fca_conduct_sample.json").read_text())
    example = json.loads((REPO / "examples/data/fca_sample_regulations.json").read_text())
    assert bundled == example


@pytest.mark.parametrize("model", [None, "  "])
@pytest.mark.parametrize("key", [None, "dummy"])
def test_local_tour_needs_model_before_client_creation(monkeypatch, model, key):
    from regulog_core.samples import tour

    def unexpected_check():
        pytest.fail("Validate the model before checking optional dependencies")

    monkeypatch.setattr(tour, "llm_available", unexpected_check)

    monkeypatch.setenv("OPENAI_BASE_URL", "http://127.0.0.1:11434/v1")
    for name, value in [("OPENAI_API_KEY", key), ("REGULOG_LLM_MODEL", model)]:
        if value is None:
            monkeypatch.delenv(name, raising=False)
        else:
            monkeypatch.setenv(name, value)
    result = tour._ingest_with_llm([])
    assert result["ran"] is False
    assert "REGULOG_LLM_MODEL" in result["reason"]
