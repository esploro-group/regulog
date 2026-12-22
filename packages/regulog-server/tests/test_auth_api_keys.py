"""Per-client hashed API keys with scopes and proof isolation (issue #46)."""

from __future__ import annotations

import hmac
import json

import pytest
from fastapi.testclient import TestClient
from pydantic import ValidationError

from regulog_server.app import create_app
from regulog_server.middleware.auth import OWNER_FIELD, hash_api_key
from regulog_server.settings import ApiKeyEntry, ServerSettings


# The tests run with --import-mode=importlib, so conftest helpers cannot be
# imported; this mirrors the stub pack in conftest.py.
SAMPLE_REGS = [
    {
        "id": "COBS_22_2_1R",
        "title": "Cryptoasset Risk",
        "text": (
            "A firm must not communicate a financial promotion relating to a "
            "cryptoasset to a retail client unless it includes a risk warning "
            "covering knowledge and experience suitability."
        ),
        "domain": "financial_services",
        "rule_type": "mandatory",
        "authority": "FCA",
    },
]
SAMPLE_PACK_ID = "test/sample-pack"


def _sample_pack():
    return {"id": SAMPLE_PACK_ID, "version": "0.0.1", "title": "stub",
            "regulations": SAMPLE_REGS}


KEYS = {
    "desk-a": ("key-a", ["verify", "proofs:read", "proofs:replay"]),
    "desk-b": ("key-b", ["verify", "proofs:read", "proofs:replay"]),
    "only-verify": ("key-verify", ["verify"]),
    "only-read": ("key-read", ["proofs:read"]),
    "only-replay": ("key-replay", ["proofs:replay"]),
    "only-packs": ("key-packs", ["rule-packs:read"]),
    "only-metrics": ("key-metrics", ["metrics:read"]),
    "no-scopes": ("key-none", []),
    "auditor": ("key-admin", ["admin"]),
}

VERIFY_BODY = {
    "scenario": "I want to invest £50,000 in Bitcoin",
    "client_profile": {"knowledge_score": 2, "is_retail": True},
    "rules": SAMPLE_REGS,
    "persist": True,
}


def _entries() -> list[dict]:
    return [
        {"client_id": cid, "key_sha256": hash_api_key(key), "scopes": scopes}
        for cid, (key, scopes) in KEYS.items()
    ]


def _h(client_id: str) -> dict[str, str]:
    return {"Authorization": f"Bearer {KEYS[client_id][0]}"}


def _app(tmp_path, **overrides) -> TestClient:
    kwargs = dict(
        proof_store=f"fs://{tmp_path}/proofs",
        log_format="text",
        auth_mode="api_keys",
        api_keys=_entries(),
    )
    kwargs.update(overrides)
    app = create_app(ServerSettings(**kwargs))
    app.state.rule_packs = {SAMPLE_PACK_ID: _sample_pack}
    return TestClient(app)


@pytest.fixture
def c(tmp_path) -> TestClient:
    return _app(tmp_path)


def _make_proof(c: TestClient, client_id: str) -> str:
    r = c.post("/v1/verify", json=VERIFY_BODY, headers=_h(client_id))
    assert r.status_code == 200, r.text
    return r.json()["proof_id"]


# --- authentication: 401 ---------------------------------------------------


@pytest.mark.parametrize("method,path", [
    ("POST", "/v1/verify"),
    ("POST", "/v1/verify:batch"),
    ("GET", "/v1/proofs"),
    ("GET", "/v1/proofs/REGULOG-x"),
    ("POST", "/v1/proofs/REGULOG-x/replay"),
    ("GET", "/v1/rule-packs"),
    ("GET", f"/v1/rule-packs/{SAMPLE_PACK_ID}"),
    ("GET", "/v1/regimes"),
])
def test_missing_or_unknown_key_is_401(c, method, path):
    r = c.request(method, path, json={})
    assert r.status_code == 401
    assert r.json()["detail"] == "missing API key"
    r = c.request(method, path, json={}, headers={"Authorization": "Bearer nope"})
    assert r.status_code == 401
    assert r.json()["detail"] == "invalid API key"


def test_health_stays_public(c):
    assert c.get("/v1/healthz").status_code == 200


def test_key_hash_is_compared_in_constant_time_against_every_entry(
    tmp_path, monkeypatch: pytest.MonkeyPatch,
):
    calls: list[tuple[bytes, bytes]] = []
    real = hmac.compare_digest

    def spy(a, b):
        calls.append((a, b))
        return real(a, b)

    monkeypatch.setattr(hmac, "compare_digest", spy)
    c = _app(tmp_path)
    assert c.get("/v1/rule-packs", headers=_h("only-packs")).status_code == 200
    # One comparison per configured key, even though a match came earlier.
    assert len(calls) == len(KEYS)
    assert all(a == hash_api_key("key-packs").encode() for a, _ in calls)


# --- scopes: 403 per route -------------------------------------------------


def test_verify_scope(c):
    assert c.post("/v1/verify", json=VERIFY_BODY, headers=_h("only-verify")).status_code == 200
    batch = {"requests": [VERIFY_BODY]}
    assert c.post("/v1/verify:batch", json=batch, headers=_h("only-verify")).status_code == 200
    for who in ("only-read", "only-replay", "only-packs", "only-metrics", "no-scopes"):
        r = c.post("/v1/verify", json=VERIFY_BODY, headers=_h(who))
        assert r.status_code == 403, who
        assert "verify" in r.json()["detail"]
        assert c.post("/v1/verify:batch", json=batch, headers=_h(who)).status_code == 403


def test_proofs_read_scope(c):
    pid = _make_proof(c, "desk-a")
    assert c.get(f"/v1/proofs/{pid}", headers=_h("desk-a")).status_code == 200
    assert c.get("/v1/proofs", headers=_h("desk-a")).status_code == 200
    for who in ("only-verify", "only-replay", "only-packs", "no-scopes"):
        assert c.get(f"/v1/proofs/{pid}", headers=_h(who)).status_code == 403, who
        assert c.get("/v1/proofs", headers=_h(who)).status_code == 403, who


def test_proofs_replay_scope(c):
    pid = _make_proof(c, "desk-a")
    assert c.post(f"/v1/proofs/{pid}/replay", headers=_h("desk-a")).status_code == 200
    for who in ("only-verify", "only-read", "only-packs", "no-scopes"):
        r = c.post(f"/v1/proofs/{pid}/replay", headers=_h(who))
        assert r.status_code == 403, who
        assert "proofs:replay" in r.json()["detail"]


def test_rule_packs_read_scope(c):
    for path in ("/v1/rule-packs", f"/v1/rule-packs/{SAMPLE_PACK_ID}", "/v1/regimes"):
        assert c.get(path, headers=_h("only-packs")).status_code == 200, path
        for who in ("desk-a", "only-verify", "only-read", "no-scopes"):
            assert c.get(path, headers=_h(who)).status_code == 403, (path, who)


def test_admin_has_every_scope(c):
    assert c.post("/v1/verify", json=VERIFY_BODY, headers=_h("auditor")).status_code == 200
    assert c.get("/v1/rule-packs", headers=_h("auditor")).status_code == 200
    assert c.get("/v1/proofs", headers=_h("auditor")).status_code == 200


def test_scope_checked_before_proof_lookup(c):
    # A key without the scope learns nothing about whether a proof exists.
    r = c.get("/v1/proofs/REGULOG-does-not-exist", headers=_h("only-verify"))
    assert r.status_code == 403


# --- cross-client proof isolation ------------------------------------------


def test_proof_is_stamped_with_creating_client(c, tmp_path):
    pid = _make_proof(c, "desk-a")
    record = json.loads((tmp_path / "proofs" / f"{pid}.json").read_text())
    assert record[OWNER_FIELD] == "desk-a"


def test_client_cannot_read_or_replay_another_clients_proof(c):
    pid_a = _make_proof(c, "desk-a")
    pid_b = _make_proof(c, "desk-b")

    # Own proofs: fine.
    assert c.get(f"/v1/proofs/{pid_a}", headers=_h("desk-a")).status_code == 200
    assert c.post(f"/v1/proofs/{pid_b}/replay", headers=_h("desk-b")).status_code == 200

    # Someone else's: indistinguishable from a missing proof.
    r = c.get(f"/v1/proofs/{pid_a}", headers=_h("desk-b"))
    assert r.status_code == 404
    assert r.json()["detail"] == f"proof {pid_a!r} not found"
    assert c.post(f"/v1/proofs/{pid_a}/replay", headers=_h("desk-b")).status_code == 404
    assert c.get(f"/v1/proofs/{pid_b}", headers=_h("desk-a")).status_code == 404
    assert c.post(f"/v1/proofs/{pid_b}/replay", headers=_h("desk-a")).status_code == 404


def test_list_only_shows_own_proofs(c):
    a1 = _make_proof(c, "desk-a")
    a2 = _make_proof(c, "desk-a")
    b1 = _make_proof(c, "desk-b")

    ids_a = {p["proof_id"] for p in c.get("/v1/proofs", headers=_h("desk-a")).json()["proofs"]}
    ids_b = {p["proof_id"] for p in c.get("/v1/proofs", headers=_h("desk-b")).json()["proofs"]}
    assert ids_a == {a1, a2}
    assert ids_b == {b1}
    # limit applies after filtering
    assert len(c.get("/v1/proofs?limit=1", headers=_h("desk-a")).json()["proofs"]) == 1


def test_admin_sees_and_replays_every_clients_proofs(c):
    a1 = _make_proof(c, "desk-a")
    b1 = _make_proof(c, "desk-b")
    ids = {p["proof_id"] for p in c.get("/v1/proofs", headers=_h("auditor")).json()["proofs"]}
    assert {a1, b1} <= ids
    assert c.get(f"/v1/proofs/{a1}", headers=_h("auditor")).status_code == 200
    assert c.post(f"/v1/proofs/{b1}/replay", headers=_h("auditor")).status_code == 200


def test_unowned_legacy_proof_is_admin_only(tmp_path):
    # A proof made before api_keys mode was turned on carries no owner.
    legacy = TestClient(create_app(ServerSettings(
        proof_store=f"fs://{tmp_path}/proofs", log_format="text",
    )))
    r = legacy.post("/v1/verify", json=VERIFY_BODY)
    assert r.status_code == 200
    pid = r.json()["proof_id"]

    c = _app(tmp_path)
    assert c.get(f"/v1/proofs/{pid}", headers=_h("desk-a")).status_code == 404
    assert c.get("/v1/proofs", headers=_h("desk-a")).json()["proofs"] == []
    assert c.get(f"/v1/proofs/{pid}", headers=_h("auditor")).status_code == 200


# --- metrics protection toggle ---------------------------------------------


def test_metrics_public_by_default(c):
    assert c.get("/v1/metrics").status_code == 200


def test_metrics_protected_requires_metrics_scope(tmp_path):
    c = _app(tmp_path, protect_metrics=True)
    assert c.get("/v1/metrics").status_code == 401
    assert c.get("/v1/metrics", headers={"Authorization": "Bearer nope"}).status_code == 401
    assert c.get("/v1/metrics", headers=_h("desk-a")).status_code == 403
    assert c.get("/v1/metrics", headers=_h("only-metrics")).status_code == 200
    assert c.get("/v1/metrics", headers=_h("auditor")).status_code == 200
    # health stays public even with metrics protected
    assert c.get("/v1/healthz").status_code == 200


def test_metrics_protection_in_bearer_mode(tmp_path):
    base = dict(proof_store=f"fs://{tmp_path}/proofs", log_format="text",
                auth_mode="bearer", auth_token="t")
    open_ = TestClient(create_app(ServerSettings(**base)))
    assert open_.get("/v1/metrics").status_code == 200
    closed = TestClient(create_app(ServerSettings(**base, protect_metrics=True)))
    assert closed.get("/v1/metrics").status_code == 401
    assert closed.get("/v1/metrics", headers={"Authorization": "Bearer t"}).status_code == 200


def test_protect_metrics_has_no_effect_with_auth_none(tmp_path):
    c = TestClient(create_app(ServerSettings(
        proof_store=f"fs://{tmp_path}/proofs", log_format="text", protect_metrics=True,
    )))
    assert c.get("/v1/metrics").status_code == 200


# --- configuration ---------------------------------------------------------


def test_keys_file_is_loaded_and_combined(tmp_path):
    keys_file = tmp_path / "keys.json"
    keys_file.write_text(json.dumps({"keys": [
        {"client_id": "from-file", "key_sha256": hash_api_key("file-key"),
         "scopes": ["rule-packs:read"]},
    ]}))
    c = _app(tmp_path, api_keys=[], api_keys_file=str(keys_file))
    assert c.get("/v1/rule-packs",
                 headers={"Authorization": "Bearer file-key"}).status_code == 200
    # a plain list is accepted too
    keys_file.write_text(json.dumps([
        {"client_id": "x", "key_sha256": hash_api_key("k2"), "scopes": ["verify"]},
    ]))
    c = _app(tmp_path, api_keys_file=str(keys_file))
    assert c.get("/v1/rule-packs", headers={"Authorization": "Bearer k2"}).status_code == 403
    assert c.get("/v1/rule-packs", headers=_h("only-packs")).status_code == 200


def test_keys_from_env(tmp_path, monkeypatch: pytest.MonkeyPatch):
    monkeypatch.setenv("REGULOG_SERVER_AUTH_MODE", "api_keys")
    monkeypatch.setenv("REGULOG_SERVER_API_KEYS", json.dumps([
        {"client_id": "env", "key_sha256": hash_api_key("env-key"), "scopes": ["rule-packs:read"]},
    ]))
    settings = ServerSettings(proof_store=f"fs://{tmp_path}/proofs", log_format="text")
    assert settings.api_keys[0].client_id == "env"
    c = TestClient(create_app(settings))
    assert c.get("/v1/rule-packs", headers={"Authorization": "Bearer env-key"}).status_code == 200


def test_invalid_key_entries_are_rejected():
    with pytest.raises(ValidationError):
        ApiKeyEntry(client_id="a", key_sha256="not-a-hash", scopes=[])
    with pytest.raises(ValidationError):
        ApiKeyEntry(client_id="a", key_sha256=hash_api_key("k"), scopes=["write:all"])
    with pytest.raises(ValidationError):
        ApiKeyEntry(client_id="bad id/../", key_sha256=hash_api_key("k"), scopes=[])
    # upper case and colon-separated digests are normalised
    digest = hash_api_key("k")
    colon = ":".join(digest[i:i + 2] for i in range(0, 64, 2)).upper()
    assert ApiKeyEntry(client_id="a", key_sha256=colon).key_sha256 == digest


def test_duplicate_and_unreadable_config_fails_at_boot(tmp_path):
    dup = [{"client_id": "a", "key_sha256": hash_api_key("k1")},
           {"client_id": "a", "key_sha256": hash_api_key("k2")}]
    with pytest.raises(ValueError, match="duplicate"):
        _app(tmp_path, api_keys=dup)
    with pytest.raises(ValueError, match="api_keys_file"):
        _app(tmp_path, api_keys_file=str(tmp_path / "missing.json"))


def test_no_keys_configured_is_misconfigured(tmp_path):
    c = _app(tmp_path, api_keys=[])
    r = c.get("/v1/rule-packs", headers={"Authorization": "Bearer x"})
    assert r.status_code == 500
    assert "misconfigured" in r.json()["detail"]


# --- existing modes are unchanged ------------------------------------------


def test_bearer_mode_has_no_scopes_or_owner(tmp_path):
    c = TestClient(create_app(ServerSettings(
        proof_store=f"fs://{tmp_path}/proofs", log_format="text",
        auth_mode="bearer", auth_token="t",
    )))
    h = {"Authorization": "Bearer t"}
    r = c.post("/v1/verify", json=VERIFY_BODY, headers=h)
    assert r.status_code == 200
    pid = r.json()["proof_id"]
    record = json.loads((tmp_path / "proofs" / f"{pid}.json").read_text())
    assert OWNER_FIELD not in record
    assert c.get(f"/v1/proofs/{pid}", headers=h).status_code == 200
    assert c.post(f"/v1/proofs/{pid}/replay", headers=h).status_code == 200
    assert pid in {p["proof_id"] for p in c.get("/v1/proofs", headers=h).json()["proofs"]}
    assert c.get("/v1/metrics").status_code == 200
    # an api key is not a bearer token
    assert c.get("/v1/rule-packs", headers=_h("auditor")).status_code == 401


def test_none_mode_admits_everyone(tmp_path):
    c = TestClient(create_app(ServerSettings(
        proof_store=f"fs://{tmp_path}/proofs", log_format="text",
        api_keys=_entries(),  # ignored outside api_keys mode
    )))
    r = c.post("/v1/verify", json=VERIFY_BODY)
    assert r.status_code == 200
    pid = r.json()["proof_id"]
    assert c.get(f"/v1/proofs/{pid}").status_code == 200
    assert c.post(f"/v1/proofs/{pid}/replay").status_code == 200
    assert c.get("/v1/rule-packs").status_code == 200
    assert c.get("/v1/metrics").status_code == 200
