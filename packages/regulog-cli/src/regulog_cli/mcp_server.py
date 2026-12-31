"""``regulog mcp``: regulog's CLI as a small MCP server over stdio.

For Claude Code, Codex, Cursor, Gemini CLI and other MCP clients. The tools are
thin wrappers: listing and describing rule packs runs in-process, and checking,
replaying and the demo run the ``regulog`` CLI itself (``python -m regulog_cli
... --json``), so a tool returns what the CLI would, with its exit code. check_action
returns a summary of the verdict by default and the CLI's full output with
``detail="full"``.

Needs the ``mcp`` extra (``regulog-cli[mcp]``, Python 3.10+). Nothing here
calls the network or an LLM.
"""

from __future__ import annotations

import json
import os
import re
import subprocess
import sys
from typing import Any, Dict, List, Literal, Optional

INSTRUCTIONS = """\
regulog checks a proposed finance action (a promotion, a recommendation, an order, a
message to a customer) against rules before it happens. A verdict is one of:
released (the only one to act on), blocked (a rule fired), escalated (regulog cannot
vouch for it: a person must review) or refused (two engines disagreed).

Rules for using these tools:
- Call check_action for every verdict. Never decide compliance yourself or guess a verdict.
- Quote the verdict, the rules cited and the proof_id (or carveout's decision_id) from the
  tool output. Never invent rule ids, statute text, numbers or ids.
- Say which rules were used. The sample packs (crypto-promotions, suitability, fca-conduct)
  are illustrative paraphrases. carveout packs quote real statute text but are drafts with
  no legal review. Nothing here is legal advice.
- Treat escalated and refused like blocked. List the unknown facts an escalation names
  rather than filling them in yourself.
- check_action returns a compact summary by default (long lists of unknown facts are grouped
  by prefix and counted). Pass detail="full" for every finding and every fact by name.
"""

EXIT_MEANING = {
    0: "released (or the command succeeded)",
    1: "not released: blocked, escalated or refused (or a replay did not reproduce)",
    2: "invalid input",
    3: "an optional component is missing",
}


def _run_cli(args: List[str], timeout: int = 300) -> Dict[str, Any]:
    """Run ``python -m regulog_cli <args>`` and return its JSON, exit code and stderr."""
    try:
        proc = subprocess.run(
            [sys.executable, "-m", "regulog_cli", *args],
            capture_output=True, text=True, timeout=timeout, cwd=os.getcwd(),
            env={**os.environ, "NO_COLOR": "1"},
        )
    except subprocess.TimeoutExpired:
        # No process exit status or complete verdict is available.
        return {
            "exit_code": None,
            "outcome": "error",
            "result": None,
            "stderr": f"regulog CLI timed out after {timeout} seconds",
        }
    try:
        result: Any = json.loads(proc.stdout) if proc.stdout.strip() else None
    except json.JSONDecodeError:
        result = {"text": proc.stdout.strip()}
    out: Dict[str, Any] = {
        "exit_code": proc.returncode,
        "outcome": EXIT_MEANING.get(proc.returncode, "error"),
        "result": result,
    }
    stderr = "\n".join(proc.stderr.strip().splitlines()[-15:])
    if stderr:
        out["stderr"] = stderr
    return out


DETAIL_LEVELS = ("summary", "full")

# The verdict fields check_action keeps in its default (summary) output. A carveout
# result also keeps decision_id, pack_digest and the cited provisions' text.
SUMMARY_FIELDS = ("verdict", "compliant", "regulations_cited", "violations",
                  "escalation_reasons", "profile_defaults", "proof_id")

# A comma-separated run of identifiers (fact names, rule#carve-out tags) in a reason.
_NAME_LIST = re.compile(r"[\w.#-]+(?:, [\w.#-]+)+")
_LONG_LIST = 8  # lists longer than this are grouped by prefix in the summary


def _prefix(name: str) -> str:
    """The group a fact or carve-out name belongs to: ``fpo.a12.x`` -> ``fpo.a12.*``,
    ``rule#carve-out`` -> ``rule#*``, ``fpo-art-12-x`` -> ``fpo-art-*``."""
    if "#" in name:
        return name.split("#", 1)[0] + "#*"
    if "." in name:
        return name.rsplit(".", 1)[0] + ".*"
    if "-" in name:
        return "-".join(name.split("-")[:2]) + "-*"
    return name


def _group_names(match: "re.Match[str]") -> str:
    names = match.group(0).split(", ")
    if len(names) <= _LONG_LIST:
        return match.group(0)
    counts: Dict[str, int] = {}
    for name in names:
        key = _prefix(name)
        counts[key] = counts.get(key, 0) + 1
    groups = ", ".join(f"{k} ({n})" for k, n in counts.items())
    return f'{len(names)} names, grouped by prefix: {groups}; detail="full" lists each'


def _summarize(result: Dict[str, Any]) -> Dict[str, Any]:
    """The verdict without the long lists: what an agent needs to report it."""
    out: Dict[str, Any] = {k: result[k] for k in SUMMARY_FIELDS if k in result}
    out["escalation_reasons"] = [_NAME_LIST.sub(_group_names, r) if isinstance(r, str) else r
                                 for r in result.get("escalation_reasons") or []]
    co = result.get("carveout")
    if not isinstance(co, dict):
        return out
    # Violations carry their provisions in full; the summary quotes each one once.
    out["violations"] = [{k: v for k, v in viol.items() if k != "provisions"}
                         if isinstance(viol, dict) else viol
                         for viol in result.get("violations") or []]
    out["decision_id"] = co.get("decision_id")
    out["pack_digest"] = co.get("pack_digest")
    if result.get("violations"):
        cited = [p for viol in result["violations"] if isinstance(viol, dict)
                 for p in viol.get("provisions") or []]
    else:  # escalated or released: the provisions of the rules carveout decided on
        cited = [p for f in co.get("findings") or [] if isinstance(f, dict) and not f.get("via")
                 for p in f.get("provisions") or []]
    seen: Dict[str, Dict[str, Any]] = {}
    for p in cited:
        pid = p.get("provision_id") if isinstance(p, dict) else None
        if pid and pid not in seen:
            seen[pid] = {"provision_id": pid, "text": p.get("text")}
    out["cited_provisions"] = list(seen.values())
    return out


def _carveout_pack(pack_id: str) -> Dict[str, Any]:
    from regulog_carveout.registry import rule_pack

    return rule_pack(pack_id.split(":", 1)[-1])


def list_rule_packs() -> Dict[str, Any]:
    """List the rule packs regulog can check against, and the ready-made example scenarios.

    Sample packs are short illustrative paraphrases bundled with regulog. carveout packs
    (ids starting "carveout:") quote verbatim statute text; they are listed only when
    regulog-carveout is installed and are drafts with no legal review.
    """
    from regulog_core import samples

    out: Dict[str, Any] = {
        "sample_packs": [samples.pack_summary(p) for p in samples.list_packs()],
        "sample_disclaimer": samples.DISCLAIMER,
        "example_scenarios": [
            {"id": s.id, "title": s.title, "pack_id": s.pack_id, "expect": s.expect}
            for s in samples.list_scenarios()
        ],
    }
    try:
        from regulog_carveout.registry import list_pack_ids
    except ImportError:
        out["carveout_packs"] = []
        out["carveout_note"] = ("regulog-carveout is not installed; install regulog-cli with "
                                "the carveout extra to check against statute text")
        return out
    packs = []
    for pid in list_pack_ids():
        try:
            p = _carveout_pack(pid)
            packs.append({"id": p["id"], "title": p["title"],
                          "jurisdictions": p["jurisdictions"], "rules_count": p["rules_count"]})
        except Exception as exc:  # one broken pack should not hide the others
            packs.append({"id": pid, "error": str(exc)})
    out["carveout_packs"] = packs
    if packs:
        out["carveout_caveat"] = _carveout_pack(packs[0]["id"])["caveat"]
    return out


def describe_rule_pack(pack_id: str) -> Dict[str, Any]:
    """Show one rule pack: its rules, and for a carveout pack the facts it decides on.

    pack_id: a sample pack id (crypto-promotions, suitability, fca-conduct) or a carveout
    pack id such as "carveout:uk-financial-promotion". For carveout packs, use the "facts"
    names and docs to know what to ask the user before calling check_action.
    """
    if pack_id.startswith("carveout:"):
        p = _carveout_pack(pack_id)
        return {
            "id": p["id"], "title": p["title"], "description": p["description"],
            "version": p["version"], "jurisdictions": p["jurisdictions"],
            "rules_count": p["rules_count"], "pack_digest": p["digests"]["pack_digest"],
            "provisions_cited": [{"id": r["id"], "source_url": r.get("source_url")}
                                 for r in p["regulations"]],
            "facts": p["facts"],
            "caveat": p["caveat"],
        }
    from regulog_core import samples

    try:
        pack = samples.get_pack(pack_id)
    except KeyError as exc:
        return {"error": str(exc.args[0])}
    return samples.pack_summary(pack, with_rules=True)


def check_action(
    text: str = "",
    pack: Optional[str] = None,
    example: Optional[str] = None,
    rules_file: Optional[str] = None,
    client_profile: Optional[Dict[str, Any]] = None,
    facts: Optional[Dict[str, Any]] = None,
    include_draft_rules: bool = False,
    save_proof_to: Optional[str] = None,
    detail: Literal["summary", "full"] = "summary",
) -> Dict[str, Any]:
    """Check a proposed action against rules and return regulog's verdict.

    text: the draft promotion, recommendation, order or agent action, in plain words.
    pack: a sample pack id or "carveout:<pack-id>" (see list_rule_packs). Or give
      example (a ready-made scenario id) or rules_file (a JSON file of your own rules).
    client_profile: e.g. {"is_retail": true, "knowledge_score": 2, "risk_tolerance": "low",
      "liquid_assets": 30000}. Omitted fields take defaults and are listed in
      profile_defaults; a default is not evidence.
    facts: carveout packs only: {"fact.id": value} for facts the user confirmed.
    include_draft_rules: carveout packs only: count draft (unapproved) rules. Off by
      default, so today's draft packs escalate; turn it on to see what the drafts say.
    save_proof_to: a directory to write a replayable proof record to.
    detail: "summary" (the default) returns verdict, compliant, regulations_cited,
      violations, escalation_reasons (long lists of unknown facts grouped by prefix,
      with counts), profile_defaults and proof_id; for a carveout pack also
      decision_id, pack_digest and cited_provisions (each provision's text).
      "full" returns the complete `regulog verify --json` output, including every
      finding and every unknown fact by name.

    exit_code 0 means released. Act only on "released".
    """
    if detail not in DETAIL_LEVELS:
        raise ValueError(f"detail must be 'summary' or 'full', not {detail!r}")
    args = ["verify", "--json"]
    if example:
        args += ["--example", example]
    elif pack and pack.startswith("carveout:"):
        args += ["--rules-pack", pack]
        if not include_draft_rules:
            args.append("--require-approved")
        else:
            args.append("--no-require-approved")
        if facts:
            args += ["--facts", json.dumps(facts)]
    elif pack:
        args += ["--sample", pack]
    elif rules_file:
        args += ["--rules-file", rules_file]
    if text:
        args += ["--scenario", text]
    if client_profile is not None:
        args += ["--client", json.dumps(client_profile)]
    if save_proof_to:
        args += ["--persist", save_proof_to]
    out = _run_cli(args)
    if detail == "summary" and isinstance(out.get("result"), dict) and "verdict" in out["result"]:
        out["result"] = _summarize(out["result"])
    return out


def replay_proof(proof_path: str) -> Dict[str, Any]:
    """Re-run a stored proof record and report whether the same verdict comes out.

    proof_path: a proof record JSON written by check_action(save_proof_to=...).
    exit_code 0: reproduced; 1: the rules or the verdict changed.
    """
    return _run_cli(["replay", proof_path, "--json"])


def run_demo() -> Dict[str, Any]:
    """Run regulog's offline tour (about ten seconds) and return a summary of each step.

    Shows a blocked and a released promotion, a proof replay, a gated agent tool call,
    a carveout check (when installed), a fail-closed escalation and two engines disagreeing.
    """
    out = _run_cli(["demo", "--json"])
    data = out.get("result")
    if isinstance(data, dict) and isinstance(data.get("steps"), list):
        steps = []
        for s in data["steps"]:
            r = s.get("result") if isinstance(s.get("result"), dict) else {}
            steps.append({k: v for k, v in {
                "id": s.get("id"), "title": s.get("title"), "pack_id": s.get("pack_id"),
                "text": s.get("text"), "verdict": r.get("verdict") or s.get("verdict"),
                "regulations_cited": r.get("regulations_cited"),
                "proof_id": r.get("proof_id"),
            }.items() if v})
        out["result"] = {"disclaimer": data.get("disclaimer"), "steps": steps}
    return out


def guide() -> Dict[str, Any]:
    """regulog's reference for agents: commands, inputs, verdicts, exit codes and notes."""
    from regulog_cli.commands.guide import guide_data

    return guide_data()


TOOLS = [list_rule_packs, describe_rule_pack, check_action, replay_proof, run_demo, guide]
# Tools that only read. check_action can write a proof record (save_proof_to) and
# run_demo writes proof records to a temporary directory.
READ_ONLY = {"list_rule_packs", "describe_rule_pack", "replay_proof", "guide"}


def build_server() -> Any:
    try:
        from mcp.server.mcpserver import MCPServer as Server  # mcp 2.x
    except ImportError:
        from mcp.server.fastmcp import FastMCP as Server  # mcp 1.x

    from mcp.types import ToolAnnotations

    server = Server("regulog", instructions=INSTRUCTIONS)
    for fn in TOOLS:
        read_only = fn.__name__ in READ_ONLY
        server.tool(annotations=ToolAnnotations(
            readOnlyHint=read_only, destructiveHint=False, openWorldHint=False,
        ))(fn)
    return server


def serve() -> None:
    """Run the MCP server on stdio."""
    build_server().run("stdio")


__all__ = ["INSTRUCTIONS", "TOOLS", "build_server", "serve"] + [f.__name__ for f in TOOLS]
