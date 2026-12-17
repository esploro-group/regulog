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
