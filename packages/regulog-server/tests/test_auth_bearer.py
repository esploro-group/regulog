"""Bearer-token auth mode and constant-time comparison (issue #15)."""

from __future__ import annotations

import hmac

import pytest
from fastapi.testclient import TestClient

from regulog_server.app import create_app
from regulog_server.settings import ServerSettings


def _client(tmp_path, auth_token: str | None = "t") -> TestClient:
    settings = ServerSettings(
        proof_store=f"fs://{tmp_path}/proofs",
        log_format="text",
        auth_mode="bearer",
        auth_token=auth_token,
    )
    return TestClient(create_app(settings))


def test_bearer_missing_header_is_rejected(tmp_path):
    c = _client(tmp_path)
    r = c.get("/v1/rule-packs")
    assert r.status_code == 401
    assert "missing bearer token" in r.json()["detail"]


def test_bearer_wrong_scheme_is_rejected(tmp_path):
    c = _client(tmp_path)
    r = c.get("/v1/rule-packs", headers={"Authorization": "Basic dDp0"})
    assert r.status_code == 401
    assert "missing bearer token" in r.json()["detail"]


def test_bearer_wrong_token_is_rejected(tmp_path):
    c = _client(tmp_path, auth_token="t")
    r = c.get("/v1/rule-packs", headers={"Authorization": "Bearer wrong"})
    assert r.status_code == 401
    assert "invalid bearer token" in r.json()["detail"]


def test_bearer_correct_token_is_accepted(tmp_path):
    c = _client(tmp_path, auth_token="t")
    r = c.get("/v1/rule-packs", headers={"Authorization": "Bearer t"})
    assert r.status_code == 200


def test_bearer_health_stays_public(tmp_path):
    c = _client(tmp_path, auth_token="t")
    assert c.get("/v1/healthz").status_code == 200


def test_bearer_uses_constant_time_compare_digest(tmp_path, monkeypatch: pytest.MonkeyPatch):
    calls: list[tuple[object, object]] = []
    real_compare = hmac.compare_digest

    def spy_compare(a, b):
        calls.append((a, b))
        return real_compare(a, b)

    monkeypatch.setattr(hmac, "compare_digest", spy_compare)
    c = _client(tmp_path, auth_token="secret-token")

    assert c.get("/v1/rule-packs", headers={"Authorization": "Bearer wrong"}).status_code == 401
    assert c.get("/v1/rule-packs", headers={"Authorization": "Bearer secret-token"}).status_code == 200
    assert calls == [
        (b"wrong", b"secret-token"),
        (b"secret-token", b"secret-token"),
    ]
