"""The hero scenario through every regulog surface: Python, CLI, server, replay."""

from __future__ import annotations

import json
import shutil
from pathlib import Path

import pytest
from typer.testing import CliRunner

from regulog_carveout import CarveoutVerifier, make_record, replay
from regulog_carveout.hero import (
    HERO_DEPLOYMENT_FACTS,
    HERO_PACK,
    HERO_PROFILE,
    HERO_PROVISION,
    HERO_TEXT,
    hero_verifier,
    run_hero,
)
from regulog_carveout.llm import LLMFactExtractor
from regulog_cli.app import app as cli

S21_1 = ("A person (“A”) must not, in the course of business, communicate an invitation or "
         "inducement to")


def test_hero_is_blocked_with_the_verbatim_s21_citation():
    result = hero_verifier().check(HERO_TEXT, HERO_PROFILE)
    assert result.verdict == "blocked" and result.compliant is False
    assert result.regulations_cited[0] == HERO_PROVISION
    (v,) = result.violations
    assert v["rule"] == "uk.fsma.s21.financial_promotion_restriction"
    first = v["provisions"][0]
    assert first["provision_id"] == HERO_PROVISION and first["text"] == S21_1
    assert first["sha256_verified"] is True and first["licence"] == "OGL-3.0"
    assert S21_1 in v["message"] and "engage in investment activity" in v["message"]
    facts = result.carveout["facts"]
    assert set(facts["extracted"]) == {
        "comm.relates_to_qualifying_cryptoasset", "comm.subject_matter",
        "comm.is_invitation_or_inducement", "fpo.a19.made_only_to_investment_professionals"}
    assert all(e["extractor"] == "regulog.uk-promotion/v1" for e in facts["extracted"].values())
    assert set(facts["supplied"]) == set(HERO_DEPLOYMENT_FACTS)
    assert facts["unknown"] and "comm.relates_only_to_qualifying_cryptoassets" in facts["unknown"]
    assert "draft" in result.carveout["caveat"]


def test_hero_with_carveouts_default_escalates():
    result = hero_verifier(require_approved=True).check(HERO_TEXT, HERO_PROFILE)
    assert result.verdict == "escalated"
    assert result.carveout["verdict"] == "escalate"


def test_hero_without_deployment_facts_escalates_naming_what_is_missing():
    result = CarveoutVerifier(HERO_PACK, require_approved=False).check(HERO_TEXT, HERO_PROFILE)
    assert result.verdict == "escalated"
    assert any("communicator.is_authorised" in r for r in result.escalation_reasons)


def test_hero_crypto_pack_also_cites_s21_via_delegation():
    result = CarveoutVerifier("uk-crypto-promotions", facts=HERO_DEPLOYMENT_FACTS,
                              require_approved=False).check(HERO_TEXT, HERO_PROFILE)
    assert result.verdict in ("blocked", "escalated")
    assert result.verdict != "released"
    assert result.carveout["facts"]["extracted"]["product.kind"]["value"] == \
        "qualifying_cryptoasset"
    assert result.carveout["facts"]["extracted"]["promo.incentive_offered"]["value"] is True


def test_hero_replay_reproduces_decision_id():
    out = run_hero()
    report = replay(out["record"])
    assert report["reproduced"] is True
    assert report["replayed"]["decision_id"] == out["result"]["carveout"]["decision_id"]


def test_decision_id_is_the_same_through_python_cli_and_server(tmp_path):
    python_id = run_hero()["result"]["carveout"]["decision_id"]
    facts = tmp_path / "facts.json"
    facts.write_text(json.dumps(HERO_DEPLOYMENT_FACTS))
    runner = CliRunner()
    res = runner.invoke(cli, [
        "verify", "--json", "--rules-pack", f"carveout:{HERO_PACK}", "--no-require-approved",
        "--facts", f"@{facts}", "--client", json.dumps(HERO_PROFILE), "--scenario", HERO_TEXT,
        "--persist", str(tmp_path / "proofs")])
    assert res.exit_code == 1, res.output
    body = json.loads(res.stdout[res.stdout.index("{"):])
    assert body["verdict"] == "blocked"
    assert body["carveout"]["decision_id"] == python_id
    (proof,) = list((tmp_path / "proofs").glob("*.json"))
    rep = runner.invoke(cli, ["replay", str(proof), "--json"])
    assert rep.exit_code == 0, rep.output
    payload = json.loads(rep.stdout[rep.stdout.index("{"):])
    assert payload["matches"] is True and payload["replay_decision_id"] == python_id

    from fastapi.testclient import TestClient

    from regulog_server.app import create_app
    from regulog_server.settings import ServerSettings

    app = create_app(ServerSettings(proof_store=str(tmp_path / "server-proofs"),
                                    persist_proofs=True, log_format="text"))
    with TestClient(app) as client:
        r = client.post("/v1/verify", json={
            "scenario": HERO_TEXT, "client_profile": HERO_PROFILE,
            "rules_pack": f"carveout:{HERO_PACK}", "facts": HERO_DEPLOYMENT_FACTS,
            "require_approved": False})
        assert r.status_code == 200, r.text
        body = r.json()
        assert body["verdict"] == "blocked"
        assert body["carveout"]["decision_id"] == python_id
        assert body["violations"][0]["provisions"][0]["text"] == S21_1
        rr = client.post(f"/v1/proofs/{body['proof_id']}/replay")
        assert rr.status_code == 200, rr.text
        assert rr.json()["decision_id_matches"] is True
        assert rr.json()["verdict_matches"] is True
        packs = client.get("/v1/rule-packs").json()["packs"]
        assert f"carveout:{HERO_PACK}" in {p["id"] for p in packs}
        detail = client.get(f"/v1/rule-packs/carveout:{HERO_PACK}").json()
        assert detail["metadata"]["backend"] == "carveout"
        assert "comm.form" in detail["metadata"]["facts"]
        # default require_approved escalates; facts on a non-backend pack are rejected
        r = client.post("/v1/verify", json={
            "scenario": HERO_TEXT, "client_profile": HERO_PROFILE,
            "rules_pack": f"carveout:{HERO_PACK}", "facts": HERO_DEPLOYMENT_FACTS})
        assert r.json()["verdict"] == "escalated"
        r = client.post("/v1/verify", json={
            "scenario": HERO_TEXT, "client_profile": HERO_PROFILE,
            "rules": [{"id": "R", "text": "crypto"}], "facts": {"x": 1}})
        assert r.status_code == 422
        r = client.post("/v1/verify", json={
            "scenario": HERO_TEXT, "client_profile": HERO_PROFILE,
            "rules_pack": "carveout:no-such-pack"})
        assert r.status_code == 503


def test_cli_rejects_facts_without_a_backend_pack(tmp_path):
    rules = tmp_path / "rules.json"
    rules.write_text(json.dumps([{"id": "R", "text": "crypto"}]))
    res = CliRunner().invoke(cli, ["verify", "--rules-file", str(rules), "--facts", "{}",
                                   "--scenario", "x"])
    assert res.exit_code == 2
    assert "fact-based rule pack" in res.output


# -- route c: the LLM extractor, with a fake model (tests never call a real one) ----------


def test_llm_extractor_keeps_only_facts_with_verbatim_evidence():
    def fake(prompt, schema):
        assert "comm.form" in json.dumps(schema)
        return {"facts": [
            {"name": "comm.relates_to_qualifying_cryptoasset", "value": "true",
             "evidence": "Buy Bitcoin"},                                   # kept
            {"name": "communicator.is_authorised", "value": "true",
             "evidence": "Acme Wealth is FCA authorised"},                  # not in text
            {"name": "comm.form", "value": "telepathy", "evidence": "Buy Bitcoin"},  # bad enum
        ]}

    ex = LLMFactExtractor(complete=fake)
    result = CarveoutVerifier(HERO_PACK, extractors=[ex], require_approved=False).check(
        HERO_TEXT, HERO_PROFILE)
    extracted = result.carveout["facts"]["extracted"]
    assert list(extracted) == ["comm.relates_to_qualifying_cryptoasset"]
    assert extracted["comm.relates_to_qualifying_cryptoasset"]["extractor"].endswith(
        "(unverified)")
    report = result.carveout["facts"]["extractors"][0]
    assert "dropped 2" in report["note"]
    # replay reuses the stored LLM facts instead of calling the model again
    assert replay(make_record(result))["reproduced"] is True


def test_llm_extractor_without_a_key_does_nothing(monkeypatch):
    monkeypatch.delenv("OPENAI_API_KEY", raising=False)
    ex = LLMFactExtractor()
    assert ex.available() is False
    assert ex.extract(HERO_TEXT, None, {}) == []
    assert "OPENAI_API_KEY" in ex.last_note


@pytest.mark.skipif(not (shutil.which("lake") or (Path.home() / ".elan/bin/lake").exists()),
                    reason="Lean (lake) is not installed")
def test_certify_records_a_lean_certificate():
    result = hero_verifier(certify=True).check(HERO_TEXT, HERO_PROFILE)
    cert = result.carveout["certificate"]
    assert cert["passed"] is True and cert["matches_decision"] is True
    assert len(cert["cert_sha256"]) == 64
    assert result.verdict == "blocked"
