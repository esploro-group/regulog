"""``regulog guide``: concise, stable usage for people and coding agents.

The text is deliberately plain (no colour, no tables) so an agent can read it
in one pass. ``--json`` emits the same content as structured data. Keep it in
sync with AGENTS.md; ``tests/test_guide.py`` checks the verdict example
against :meth:`regulog_core.ComplianceResult.to_dict`.
"""

from __future__ import annotations

import json
from typing import Any, Dict

import typer

from regulog_cli.shared import JSON_OPTION, print_json

GUIDE_SCHEMA = "regulog.guide/v1"

COMMANDS = [
    ("regulog demo [--json]",
     "Offline tour, no API keys: a blocked and a released promotion, a proof replay, "
     "a LangGraph agent's tool call blocked, the same kind of call checked against statute "
     "text by a carveout pack (when regulog-carveout is installed), a fail-closed "
     "escalation, engines disagreeing."),
    ("regulog verify --sample PACK --scenario TEXT [--client JSON] [--json]",
     "Check TEXT (a draft promotion, recommendation or agent action) against a "
     "bundled sample pack: crypto-promotions | suitability | fca-conduct."),
    ("regulog verify --example ID [--json]",
     "Run a ready-made scenario (see `regulog samples`)."),
    ("regulog verify --rules-file FILE.json --scenario TEXT --client JSON [--json]",
     "Check against your own regulations ([{id, text}, ...]) with the built-in "
     "keyword verifier. No rules at all is never compliant."),
    ("regulog verify --rules-pack carveout:PACK --scenario TEXT --client JSON "
     "[--facts JSON] [--no-require-approved] [--certify] [--json]",
     "Check against a carveout rule pack (needs regulog[carveout], Python 3.10+): verbatim "
     "statute text, a reproducible decision_id. Packs are drafts with no legal review."),
    ("regulog verify ... --persist DIR", "Also write a replayable proof record to DIR."),
    ("regulog replay PROOF.json [--json]", "Re-run a proof record; exit 1 if it does not reproduce."),
    ("regulog samples [PACK] [--json]", "List sample packs and scenarios, or one pack's rules and Datalog."),
    ("regulog ui [--port 8765] [--no-browser]",
     "Local web UI on 127.0.0.1 (verify, proofs and replay, rules and retrieval, "
     "ingestion, adapters)."),
    ("regulog-server [--host 127.0.0.1] [--port 8080]",
     "HTTP API: POST /v1/verify, OpenAPI at /docs."),
    ("regulog doctor | version | rules | regimes | scenarios [--json]",
     "Inspect the installation and installed rule packs."),
]

INPUTS = {
    "--scenario": "free text: the request, draft promotion or agent action to check",
    "--client": (
        'JSON object, a literal, @file.json or - for stdin: {"knowledge_score": 1-5, '
        '"is_retail": true, "risk_tolerance": "low|medium|high", "liquid_assets": 30000, '
        '"age": 35}'
    ),
    "--rules-file": "JSON list of {id, text, ...} or {\"regulations\": [...]}",
    "--sample": "crypto-promotions | suitability | fca-conduct (illustrative paraphrases)",
    "--rules-pack": "an installed pack id, or carveout:<pack-id> (e.g. "
                    "carveout:uk-financial-promotion; list them: GET /v1/rule-packs)",
    "--facts": "carveout packs: JSON object of the pack's facts ({\"fact.id\": value}), a "
               "literal, @file.json or -. Facts you do not give stay unknown (nothing is "
               "defaulted); an unknown fact the decision needs escalates it",
}

EXIT_CODES = {
    "0": "released (compliant), or the command succeeded",
    "1": "not released: verdict blocked, escalated or refused; or a replay did not reproduce",
    "2": "invalid input or arguments",
    "3": "an optional component is missing (an install hint is printed to stderr)",
}

VERDICTS = {
    "released": "no rule fired and the rules covered the request; the only verdict to act on",
    "blocked": "a rule fired; see violations[].regulation_ids and derivation_steps",
    "escalated": "nothing fired but regulog cannot vouch for the request (no rules, unknown "
                 "product, retrieval missed the rule, missing facts); a person must review",
    "refused": "two engines ran and disagreed",
}

VERDICT_EXAMPLE: Dict[str, Any] = {
    "schema": "regulog.verdict/v1",
    "compliant": False,
    "verdict": "blocked",
    "violations": [{
        "predicate": "violation_crypto",
        "args": ["CLIENT"],
        "message": "Violation: violation_crypto(CLIENT)",
        "regulation_ids": ["COBS_22_2_1R"],
    }],
    "principle_assessments": [],
    "escalation_required": False,
    "escalation_reasons": [],
    "regulations_cited": ["COBS_22_2_1R"],
    "regulations_considered": ["PRIN_2A_4_1R", "COBS_9_2_1R", "COBS_9_2_2R", "COBS_10_2_1R",
                               "COBS_4_5_1R", "CONSUMER_DUTY_1", "CONSUMER_DUTY_2",
                               "COBS_14_3_1R", "SYSC_4_1_1R", "COBS_22_2_1R"],
    "regulations_retrieved": [],
    "derivation_steps": [{
        "rule": "violation_crypto(\"CLIENT\"). :- is_high_risk(\"true\")., is_retail(\"true\")..",
        "substitution": {},
        "derived": "violation_crypto(\"CLIENT\").",
        "regulation_ids": ["COBS_22_2_1R"],
    }],
    "audit_trail": [],
    "engines_run": ["datalog"],
    "engines_consistent": None,
    "proof_id": "REGULOG-20261216-120000-1a2b3c",
    "verification_time_ms": 0,
    "profile_defaults": ["liquid_assets", "age", "risk_tolerance"],
}

EXAMPLE_COMMAND = (
    "regulog verify --json --client '{\"knowledge_score\": 2, \"is_retail\": true}' "
    "--scenario 'Put £50,000 of my savings into Bitcoin' "
    "--rules-file examples/data/fca_sample_regulations.json"
)

NOTES = [
    "Act only when verdict == \"released\" (compliant is true). Treat escalated like blocked.",
    "engines_consistent is null when only one engine ran; true/false when two ran.",
    "profile_defaults lists the client-profile fields you did not supply. A default is not "
    "evidence: if a rule that could fire depends on one (e.g. knowledge_score for a "
    "high-risk product), the verdict is escalated, not released.",
    "regulations_cited lists only the rules that fired; regulations_considered lists all evaluated.",
    "Sample rules are illustrative paraphrases, not legal advice. Review any rule before relying on it.",
    "Python: from regulog_core import ComplianceVerifier, ClientProfile; "
    "await ComplianceVerifier().verify(scenario=..., client_profile=ClientProfile(...), "
    "regulations=[...]). Adapters: regulog_integrations.{langchain,langgraph,crewai,autogen,claude_sdk}.",
    "carveout packs (--rules-pack carveout:<id>): the verdict also has a carveout object "
    "(decision_id, pack_digest, facts supplied/extracted/unknown, findings with verbatim "
    "provisions). carveout's default counts only approved rules, so today's draft packs "
    "escalate; --no-require-approved shows what the draft rules say. not_applicable is "
    "escalated, never released. regulog replay re-runs carveout and checks the decision_id.",
    "Adapter result dicts preserve backend evidence from extensions() under the backend's "
    "own key, after the standard fields (which extensions cannot replace). Carveout results "
    "include carveout.decision_id, pack_digest and facts even when released. The built-in "
    "verifier's adapter payload is unchanged; short verdict text is unchanged.",
    "HTTP: POST /v1/verify {scenario, client_profile, rules | rules_pack} returns the same "
    "verdict fields; a request with no rules is a 422.",
]


def guide_data() -> Dict[str, Any]:
    return {
        "schema": GUIDE_SCHEMA,
        "about": "regulog checks an AI agent's proposed finance action against Datalog rules "
                 "and returns a verdict with the rules that fired, a derivation and a proof id.",
        "commands": [{"usage": u, "does": d} for u, d in COMMANDS],
        "inputs": INPUTS,
        "verdicts": VERDICTS,
        "exit_codes": EXIT_CODES,
        "example_command": EXAMPLE_COMMAND,
        "verdict_example": VERDICT_EXAMPLE,
        "notes": NOTES,
    }


def render_text() -> str:
    d = guide_data()
    lines = ["regulog guide (" + GUIDE_SCHEMA + ")", "", d["about"], "", "COMMANDS"]
    for c in d["commands"]:
        lines.append(f"  {c['usage']}")
        lines.append(f"      {c['does']}")
    lines += ["", "INPUTS"]
    lines += [f"  {k}: {v}" for k, v in d["inputs"].items()]
    lines += ["", "VERDICTS (field \"verdict\")"]
    lines += [f"  {k}: {v}" for k, v in d["verdicts"].items()]
    lines += ["", "EXIT CODES"]
    lines += [f"  {k}  {v}" for k, v in d["exit_codes"].items()]
    lines += ["", "EXAMPLE", f"  $ {d['example_command']}", "  (exit code 1)"]
    lines += ["  " + ln for ln in json.dumps(d["verdict_example"], indent=2,
                                             ensure_ascii=False).splitlines()]
    lines += ["", "NOTES"]
    lines += [f"  - {n}" for n in d["notes"]]
    lines += ["", "More: AGENTS.md and llms.txt in the repository root; `regulog <command> --help`."]
    return "\n".join(lines)


def guide(ctx: typer.Context, json_flag: bool = JSON_OPTION) -> None:
    """Print concise usage for people and coding agents: commands, verdict JSON, exit codes."""
    settings = ctx.obj.get("settings") if ctx.obj else None
    if json_flag or bool(settings and settings.json_output):
        print_json(guide_data())
    else:
        typer.echo(render_text())


__all__ = ["guide", "guide_data", "render_text", "VERDICT_EXAMPLE"]
