"""POST /v1/verify and POST /v1/verify:batch tests."""

from __future__ import annotations


class TestVerifyEndpoint:
    def test_novice_crypto_is_non_compliant(self, client, novice_crypto_request):
        r = client.post("/v1/verify", json=novice_crypto_request)
        assert r.status_code == 200, r.text
        body = r.json()
        assert body["compliant"] is False
        assert body["violations"]
        assert body["proof_id"].startswith("REGULOG-")
        assert body["regulations_cited"]

    def test_experienced_equity_is_compliant(self, client, experienced_equity_request):
        r = client.post("/v1/verify", json=experienced_equity_request)
        assert r.status_code == 200, r.text
        assert r.json()["compliant"] is True

    def test_missing_required_fields_returns_422(self, client):
        r = client.post("/v1/verify", json={})
        assert r.status_code == 422

    def test_unknown_rule_pack_returns_404_or_503(self, client):
        r = client.post(
            "/v1/verify",
            json={
                "scenario": "anything",
                "client_profile": {"knowledge_score": 3},
                "rules_pack": "nonexistent/pack-v0",
            },
        )
        assert r.status_code in (404, 503)


class TestBatchEndpoint:
    def test_batch_returns_one_result_per_request(
        self, client, novice_crypto_request, experienced_equity_request
    ):
        r = client.post(
            "/v1/verify:batch",
            json={"requests": [novice_crypto_request, experienced_equity_request]},
        )
        assert r.status_code == 200, r.text
        body = r.json()
        assert "results" in body
        assert len(body["results"]) == 2
        assert body["results"][0]["compliant"] is False
        assert body["results"][1]["compliant"] is True

    def test_empty_batch(self, client):
        r = client.post("/v1/verify:batch", json={"requests": []})
        assert r.status_code == 200
        assert r.json()["results"] == []


class TestNoRulesIsAnError:
    """Regression for #2: a request with nothing to check must not be compliant."""

    def test_verify_without_rules_or_pack_is_422(self, client):
        r = client.post("/v1/verify", json={
            "scenario": "Put £50,000 into Bitcoin",
            "client_profile": {"knowledge_score": 2},
        })
        assert r.status_code == 422, r.text

    def test_verify_with_empty_rules_list_is_422(self, client):
        r = client.post("/v1/verify", json={
            "scenario": "Put £50,000 into Bitcoin",
            "client_profile": {"knowledge_score": 2},
            "rules": [],
        })
        assert r.status_code == 422, r.text

    def test_batch_item_without_rules_is_422(self, client, novice_crypto_request):
        r = client.post("/v1/verify:batch", json={"requests": [
            novice_crypto_request,
            {"scenario": "Bitcoin", "client_profile": {"knowledge_score": 2}},
        ]})
        assert r.status_code == 422, r.text


class TestVerdictShape:
    """Regression for #4 and #5 on the wire."""

    def test_single_engine_reports_null_consistency(self, client, novice_crypto_request):
        body = client.post("/v1/verify", json=novice_crypto_request).json()
        assert body["engines_run"] == ["datalog"]
        assert body["engines_consistent"] is None

    def test_cited_is_only_the_rule_that_fired(self, client, novice_crypto_request):
        regs = novice_crypto_request["rules"] + [{
            "id": "SYSC_4_1_1R",
            "text": "A firm must have robust governance arrangements.",
        }]
        body = client.post(
            "/v1/verify", json={**novice_crypto_request, "rules": regs},
        ).json()
        assert body["verdict"] == "blocked"
        assert body["regulations_cited"] == ["COBS_22_2_1R"]
        assert body["regulations_considered"] == ["COBS_22_2_1R", "SYSC_4_1_1R"]
        assert all(v["regulation_ids"] for v in body["violations"])

    def test_missing_crypto_rule_is_escalated(self, client, novice_crypto_request):
        body = client.post("/v1/verify", json={
            **novice_crypto_request,
            "rules": [{"id": "SYSC_4_1_1R", "text": "A firm must have robust governance."}],
        }).json()
        assert body["compliant"] is False
        assert body["verdict"] == "escalated"
        assert body["escalation_required"] is True


SUITABILITY_RULE = {
    "id": "COBS_9_2_1R",
    "text": "Suitability: a firm must take reasonable steps to ensure that a personal "
            "recommendation is suitable for the client, including their knowledge and "
            "experience.",
}


def test_missing_knowledge_score_is_escalated_not_released(client):
    """Issue #52: a defaulted profile field is reported and never releases."""
    r = client.post("/v1/verify", json={
        "scenario": "Buy £50,000 of Bitcoin",
        "client_profile": {"is_retail": False},
        "rules": [SUITABILITY_RULE],
    })
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["verdict"] == "escalated"
    assert "knowledge_score" in body["profile_defaults"]
    assert any("knowledge_score" in reason for reason in body["escalation_reasons"])


def test_risk_tolerance_rejects_unknown_value_and_advertises_enum_in_openapi(client):
    bad = client.post("/v1/verify", json={
        "scenario": "Buy Bitcoin",
        "client_profile": {"risk_tolerance": "yolo"},
        "rules": [SUITABILITY_RULE],
    })
    assert bad.status_code == 422, bad.text

    for valid in ("low", "medium", "high"):
        ok = client.post("/v1/verify", json={
            "scenario": "Buy Bitcoin",
            "client_profile": {"risk_tolerance": valid},
            "rules": [SUITABILITY_RULE],
        })
        assert ok.status_code == 200, ok.text

    omitted = client.post("/v1/verify", json={
        "scenario": "Buy Bitcoin",
        "client_profile": {"knowledge_score": 4},
        "rules": [SUITABILITY_RULE],
    })
    assert omitted.status_code == 200, omitted.text
    assert "risk_tolerance" in omitted.json()["profile_defaults"]

    schema = client.get("/openapi.json")
    assert schema.status_code == 200, schema.text
    prop = schema.json()["components"]["schemas"]["ClientProfileModel"]["properties"]["risk_tolerance"]
    enum_values = prop.get("enum") or next(
        (branch["enum"] for branch in prop.get("anyOf", []) if "enum" in branch),
        None,
    )
    assert enum_values == ["low", "medium", "high"]
