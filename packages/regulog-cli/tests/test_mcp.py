"""``regulog mcp``: the MCP server's tools, and the server over real stdio."""

from __future__ import annotations

import json
import subprocess
import sys

import pytest

from regulog_cli import mcp_server


def test_check_action_blocks_a_sample_promotion(tmp_path):
    out = mcp_server.check_action(
        text="Get a £50 bonus when you buy your first Bitcoin!",
        pack="crypto-promotions", client_profile={"is_retail": True},
        save_proof_to=str(tmp_path),
    )
    assert out["exit_code"] == 1
    assert out["result"]["verdict"] == "blocked"
    assert "FCA-COBS-4.12A/no-incentives" in out["result"]["regulations_cited"]
    proofs = list(tmp_path.glob("*.json"))
    assert len(proofs) == 1
    replayed = mcp_server.replay_proof(str(proofs[0]))
    assert replayed["exit_code"] == 0


def test_check_action_runs_an_example_and_reports_bad_input():
    assert mcp_server.check_action(example="promotion-released")["result"]["verdict"] == "released"
    assert mcp_server.check_action(example="no-such-example")["exit_code"] == 2


def test_list_and_describe_sample_packs():
    packs = mcp_server.list_rule_packs()
    ids = {p["id"] for p in packs["sample_packs"]}
    assert {"crypto-promotions", "suitability", "fca-conduct"} <= ids
    assert "not legal advice" in packs["sample_disclaimer"]
    pack = mcp_server.describe_rule_pack("suitability")
    assert len(pack["regulations"]) == 3
    assert "error" in mcp_server.describe_rule_pack("nope")


def test_guide_matches_the_cli_guide():
    from regulog_cli.commands.guide import guide_data

    assert mcp_server.guide() == guide_data()


def test_server_over_stdio_lists_tools_and_calls_one():
    pytest.importorskip("mcp")
    proc = subprocess.Popen(
        [sys.executable, "-m", "regulog_cli", "mcp"],
        stdin=subprocess.PIPE, stdout=subprocess.PIPE, text=True,
    )

    def call(msg):
        proc.stdin.write(json.dumps(msg) + "\n")
        proc.stdin.flush()
        if "id" in msg:
            return json.loads(proc.stdout.readline())
        return None

    try:
        init = call({"jsonrpc": "2.0", "id": 1, "method": "initialize", "params": {
            "protocolVersion": "2025-06-18", "capabilities": {},
            "clientInfo": {"name": "test", "version": "0"}}})
        assert init["result"]["serverInfo"]["name"] == "regulog"
        assert "released" in init["result"]["instructions"]
        call({"jsonrpc": "2.0", "method": "notifications/initialized"})
        tools = call({"jsonrpc": "2.0", "id": 2, "method": "tools/list"})
        names = {t["name"] for t in tools["result"]["tools"]}
        assert {t.__name__ for t in mcp_server.TOOLS} == names
        read_only = {t["name"] for t in tools["result"]["tools"]
                     if (t.get("annotations") or {}).get("readOnlyHint")}
        assert read_only == mcp_server.READ_ONLY
        res = call({"jsonrpc": "2.0", "id": 3, "method": "tools/call", "params": {
            "name": "check_action", "arguments": {"example": "promotion-blocked"}}})
        text = res["result"]["content"][0]["text"]
        assert json.loads(text)["result"]["verdict"] == "blocked"
    finally:
        proc.stdin.close()
        proc.wait(timeout=30)


HERO = "Buy Bitcoin with Acme Wealth this week and get a £50 bonus when you buy £100 or more."
SUMMARY_KEYS = {"verdict", "compliant", "regulations_cited", "violations",
                "escalation_reasons", "profile_defaults", "proof_id"}
CARVEOUT_KEYS = SUMMARY_KEYS | {"decision_id", "pack_digest", "cited_provisions"}


def _carveout_check(**kwargs):
    pytest.importorskip("carveout")
    pytest.importorskip("regulog_carveout")
    return mcp_server.check_action(text=HERO, pack="carveout:uk-financial-promotion",
                                   client_profile={"is_retail": True}, **kwargs)


def test_check_action_summary_on_a_carveout_pack_is_compact():
    summary = _carveout_check()  # detail="summary" is the default
    full = _carveout_check(detail="full")
    s, f = summary["result"], full["result"]
    assert set(s) == CARVEOUT_KEYS
    assert s["verdict"] == f["verdict"] == "escalated"
    assert summary["exit_code"] == full["exit_code"] == 1
    assert s["decision_id"] == f["carveout"]["decision_id"]
    assert s["pack_digest"] == f["carveout"]["pack_digest"]
    assert s["cited_provisions"] and all(p["text"] for p in s["cited_provisions"])
    # The long lists are gone: unknown facts are grouped by prefix and counted.
    reason = s["escalation_reasons"][0]
    assert reason.startswith("unknown facts (supply them to decide): ")
    assert "approval.* (" in reason and 'detail="full"' in reason
    assert "approval.approver_has_s55na_permission" not in json.dumps(s)
    assert "approval.approver_has_s55na_permission" in f["escalation_reasons"][0]
    assert len(json.dumps(summary)) < 8000 < 30000 < len(json.dumps(full))


def test_check_action_summary_keeps_violations_on_a_blocked_carveout_check():
    from regulog_carveout.hero import HERO_DEPLOYMENT_FACTS

    out = _carveout_check(facts=HERO_DEPLOYMENT_FACTS, include_draft_rules=True)
    s = out["result"]
    assert set(s) == CARVEOUT_KEYS
    assert s["verdict"] == "blocked"
    assert "legislation-uk:ukpga/2000/8/section/21(1)" in s["regulations_cited"]
    assert s["violations"] and all("provisions" not in v for v in s["violations"])
    assert {p["provision_id"] for p in s["cited_provisions"]} == set(s["regulations_cited"])
    assert len(json.dumps(out)) < 8000


def test_check_action_full_is_the_cli_output_unchanged(monkeypatch):
    calls = []
    canned = {"exit_code": 1, "outcome": "x", "result": {
        "verdict": "escalated", "proof_id": "P", "carveout": {"findings": [1, 2]},
        "escalation_reasons": ["unknown facts (supply them to decide): " +
                               ", ".join(f"a.b{i}" for i in range(20))]}}

    def fake_run_cli(args, timeout=300):
        calls.append(args)
        return json.loads(json.dumps(canned))

    monkeypatch.setattr(mcp_server, "_run_cli", fake_run_cli)
    assert mcp_server.check_action(text="t", pack="carveout:p", detail="full") == canned
    mcp_server.check_action(text="t", pack="carveout:p")
    assert calls[0] == calls[1]  # the same CLI call either way


def test_check_action_summary_on_a_sample_pack():
    out = mcp_server.check_action(text="Get a £50 bonus when you buy your first Bitcoin!",
                                  pack="crypto-promotions", client_profile={"is_retail": True})
    full = mcp_server.check_action(text="Get a £50 bonus when you buy your first Bitcoin!",
                                   pack="crypto-promotions", client_profile={"is_retail": True},
                                   detail="full")
    assert set(out["result"]) == SUMMARY_KEYS
    assert out["result"]["verdict"] == full["result"]["verdict"] == "blocked"
    assert out["result"]["violations"] == full["result"]["violations"]
    assert out["result"]["regulations_cited"] == full["result"]["regulations_cited"]
    assert "derivation_steps" in full["result"]
    # Bad input has no verdict to summarise and passes through unchanged.
    assert mcp_server.check_action(example="no-such-example")["exit_code"] == 2


def test_check_action_rejects_an_unknown_detail():
    with pytest.raises(ValueError, match="detail must be 'summary' or 'full'"):
        mcp_server.check_action(example="promotion-blocked", detail="brief")


def test_replay_timeout_returns_an_error_without_partial_output(monkeypatch):
    def time_out(*args, **kwargs):
        raise subprocess.TimeoutExpired(args[0], kwargs["timeout"], output=b"partial proof")

    monkeypatch.setattr(subprocess, "run", time_out)
    result = mcp_server.replay_proof("example.json")
    assert result["exit_code"] is None
    assert result["outcome"] == "error"
    assert result["result"] is None
    assert "300" in result["stderr"]
    assert "partial proof" not in str(result)
