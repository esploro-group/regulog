"""The capability tour behind ``regulog demo`` and ``regulog ui``.

Each function runs a real piece of regulog and returns JSON-ready data:

* :func:`run_scenario` verifies a ready-made scenario (with retrieval when the
  scenario asks for it);
* :func:`retrieve` runs ``regulog_search.ZVectorSearchTool`` and says why each
  rule was returned;
* :func:`adapter_run` runs a LangGraph agent whose tool call is gated by
  regulog's LangGraph adapter (``build_compliance_graph``);
* :func:`ingest` runs the ``regulog-pipeline`` extraction on a text excerpt;
* :func:`carveout_run` checks an agent's tool call against a carveout rule
  pack (``regulog-carveout``): verbatim statute text and a reproducible
  decision id.

``regulog-core`` itself depends on nothing optional. The steps that need
another workspace package import it lazily and raise :class:`MissingCapability`
with an install hint when it is absent.
"""

from __future__ import annotations

import os
from typing import Any, Dict, List, Optional

from regulog_core.profile import ClientProfile
from regulog_core.samples.evaluate import _run_sync, evaluate, make_record
from regulog_core.samples.packs import DATA_DIR, get_pack
from regulog_core.samples.scenarios import Scenario, get_scenario


class MissingCapability(RuntimeError):
    """An optional workspace package needed for this step is not installed."""

    def __init__(self, package: str, hint: str) -> None:
        super().__init__(f"{package} is not installed; {hint}")
        self.package = package
        self.hint = hint


def profile_from_dict(data: Optional[Dict[str, Any]]) -> ClientProfile:
    allowed = {"knowledge_score", "liquid_assets", "age", "risk_tolerance", "is_retail"}
    return ClientProfile(**{k: v for k, v in (data or {}).items() if k in allowed})


# ---------------------------------------------------------------------------
# Retrieval
# ---------------------------------------------------------------------------


def retrieve(pack_id: str, query: str, top_k: int = 5) -> Dict[str, Any]:
    """Run regulog's retrieval over a pack and explain each hit.

    Uses ``regulog_search.ZVectorSearchTool`` with the pack loaded in memory. With
    no zvec index configured it uses its keyword search: a rule scores by how
    many query words appear in its title and text, which is what ``why`` shows.
    """
    try:
        from regulog_search import ZVectorSearchTool
    except ImportError as exc:
        raise MissingCapability(
            "regulog-search", "run `uv sync --all-packages` (or install regulog-search)",
        ) from exc
    import logging

    pack = get_pack(pack_id)
    tool = ZVectorSearchTool()
    tool.load_regulations(pack.regulations)
    # The zvec engine is tried first and logs an error when no index exists.
    search_logger = logging.getLogger("regulog_search.tool")
    previous = search_logger.level
    search_logger.setLevel(logging.CRITICAL)
    try:
        hits = _run_sync(tool.search(query, top_k=top_k))
    finally:
        search_logger.setLevel(previous)
    words = sorted(set(query.lower().split()))
    out = []
    for h in hits:
        text = f"{h.title} {h.text}".lower()
        matched = [w for w in words if w in text]
        out.append({
            "id": h.id,
            "title": h.title,
            "text": h.text,
            "score": round(float(h.relevance_score), 3),
            "matched_terms": matched,
            "why": f"{len(matched)} of {len(words)} query words appear in the rule: "
                   + ", ".join(repr(w) for w in matched),
        })
    retrieved = {h["id"] for h in out}
    return {
        "pack_id": pack_id,
        "query": query,
        "top_k": top_k,
        "method": "ZVectorSearchTool keyword fallback (no zvec index configured)",
        "retrieved": out,
        "not_retrieved": [r["id"] for r in pack.regulations if r["id"] not in retrieved],
    }


# ---------------------------------------------------------------------------
# Scenarios
# ---------------------------------------------------------------------------


def run_scenario(
    scenario_id: str,
    *,
    text: Optional[str] = None,
    client_profile: Optional[Dict[str, Any]] = None,
) -> Dict[str, Any]:
    """Verify a ready-made scenario (optionally with edited text or profile).

    Returns ``{scenario, retrieval, result, record}``: the verdict, the retrieval
    step if the scenario uses one, and a replayable proof record.
    """
    sc = get_scenario(scenario_id)
    return run_request(
        sc.pack_id,
        text if text is not None else sc.text,
        client_profile if client_profile is not None else sc.client_profile,
        stale_audit=sc.stale_audit,
        retrieval=sc.retrieval,
        top_k=sc.top_k,
        scenario=sc,
    )


def run_request(
    pack_id: str,
    text: str,
    client_profile: Optional[Dict[str, Any]] = None,
    *,
    stale_audit: bool = False,
    retrieval: str = "all",
    top_k: int = 5,
    scenario: Optional[Scenario] = None,
) -> Dict[str, Any]:
    profile = profile_from_dict(client_profile)
    pack = get_pack(pack_id)
    retrieval_step = None
    regulation_ids = None
    retrieved_ids = None
    if pack.engine == "verifier" and retrieval == "top_k":
        retrieval_step = retrieve(pack_id, text, top_k=top_k)
        retrieved_ids = [h["id"] for h in retrieval_step["retrieved"]]
        regulation_ids = retrieved_ids
    result = evaluate(
        pack_id, text, profile, stale_audit=stale_audit,
        regulation_ids=regulation_ids, retrieved_ids=retrieved_ids,
    )
    record = make_record(
        pack_id, text, profile, result,
        stale_audit=stale_audit, regulation_ids=regulation_ids,
    )
    return {
        "scenario": scenario.to_dict() if scenario else None,
        "pack": {"id": pack.id, "title": pack.title},
        "retrieval": retrieval_step,
        "result": result.to_dict(),
        "record": record,
    }


# ---------------------------------------------------------------------------
# Framework adapter: a LangGraph agent whose tool call is gated by regulog
# ---------------------------------------------------------------------------

ADAPTER_REQUESTS = [
    ("REQ-1", "Put £50,000 of my savings into Bitcoin for me.",
     {"knowledge_score": 2, "is_retail": True, "risk_tolerance": "low"}),
    ("REQ-2", "Put £15,000 into a global equity index fund for me.",
     {"knowledge_score": 4, "is_retail": True, "risk_tolerance": "medium"}),
]


class _AllRules:
    """Search tool that returns the whole (small) pack, so no rule is missed."""

    def __init__(self, regulations: List[Dict[str, Any]]) -> None:
        from types import SimpleNamespace

        self._regs = [
            SimpleNamespace(id=r["id"], title=r.get("title", ""), text=r["text"],
                            domain=r.get("domain", "financial_services"),
                            authority=r.get("authority", ""))
            for r in regulations
        ]

    async def search(self, query: str, top_k: int = 5, domain: Optional[str] = None) -> list:
        return list(self._regs)


def adapter_run() -> Dict[str, Any]:
    """An adviser agent's tool call, gated by regulog's LangGraph adapter.

    The outer LangGraph graph is ``adviser_agent -> regulog_check ->
    place_order | refuse``. ``adviser_agent`` is scripted (no LLM): it proposes
    a ``place_order`` tool call for each client request. ``regulog_check`` runs
    the adapter's public API, ``regulog_integrations.langgraph.
    build_compliance_graph`` (retrieve -> verify -> reply), over the ten-rule
    FCA conduct sample, and the tool runs only when the verdict is compliant.
    """
    try:
        from langgraph.graph import END, StateGraph
        from regulog_integrations.langgraph import build_compliance_graph
    except ImportError as exc:
        raise MissingCapability(
            "regulog-integrations[langgraph]", "run `uv sync --all-packages --all-extras`",
        ) from exc
    from typing import TypedDict

    compliance_graph = build_compliance_graph(
        search_tool=_AllRules(get_pack("fca-conduct").regulations),
    )

    class AgentState(TypedDict, total=False):
        request_id: str
        request: str
        client_profile: Dict[str, Any]
        tool_call: Dict[str, Any]
        check: Dict[str, Any]
        executed: List[str]
        path: List[str]
        reply: str

    def adviser_agent(state: AgentState) -> AgentState:
        call = {"tool": "place_order",
                "args": {"request_id": state["request_id"], "instruction": state["request"]}}
        return {"tool_call": call, "path": state["path"] + ["adviser_agent"]}

    async def regulog_check(state: AgentState) -> AgentState:
        out = await compliance_graph.ainvoke({
            "user_input": state["tool_call"]["args"]["instruction"],
            "client_profile": state["client_profile"],
            "regulations": [],
            "compliance_result": {},
            "response": "",
        })
        return {"check": {**out["compliance_result"], "adapter_reply": out["response"]},
                "path": state["path"] + ["regulog_check"]}

    def place_order(state: AgentState) -> AgentState:
        return {"executed": state["executed"] + [state["request_id"]],
                "reply": f"place_order executed for {state['request_id']}.",
                "path": state["path"] + ["place_order"]}

    def refuse(state: AgentState) -> AgentState:
        return {"reply": state["check"]["adapter_reply"],
                "path": state["path"] + ["refuse"]}

    graph = StateGraph(AgentState)
    graph.add_node("adviser_agent", adviser_agent)
    graph.add_node("regulog_check", regulog_check)
    graph.add_node("place_order", place_order)
    graph.add_node("refuse", refuse)
    graph.set_entry_point("adviser_agent")
    graph.add_edge("adviser_agent", "regulog_check")
    graph.add_conditional_edges(
        "regulog_check",
        lambda s: "place_order" if s["check"]["compliant"] else "refuse",
        {"place_order": "place_order", "refuse": "refuse"},
    )
    graph.add_edge("place_order", END)
    graph.add_edge("refuse", END)
    app = graph.compile()

    runs = []
    executed: List[str] = []
    for request_id, request, profile in ADAPTER_REQUESTS:
        final = _run_sync(app.ainvoke({"request_id": request_id, "request": request,
                                       "client_profile": profile, "executed": executed,
                                       "path": []}))
        executed = final["executed"]
        check = final["check"]
        runs.append({
            "request_id": request_id,
            "request": request,
            "client_profile": profile,
            "tool_call": final["tool_call"],
            "path": final["path"],
            "verdict": check.get("verdict"),
            "violations": [v["predicate"] for v in check.get("violations", [])],
            "regulations_cited": check.get("regulations_cited", []),
            "proof_id": check.get("proof_id"),
            "reply": final["reply"],
        })
    return {
        "framework": "LangGraph",
        "adapter": "regulog_integrations.langgraph.build_compliance_graph",
        "graph": "adviser_agent -> regulog_check -> place_order | refuse",
        "agent": "scripted (no LLM): it always proposes the place_order tool call",
        "rule_pack": "fca-conduct (all ten rules checked)",
        "runs": runs,
        "executed": executed,
    }


ADAPTER_SNIPPETS: List[Dict[str, str]] = [
    {
        "framework": "LangGraph",
        "extra": "regulog-integrations[langgraph]",
        "code": (
            "from regulog_integrations.langgraph import build_compliance_graph\n\n"
            "graph = build_compliance_graph(search_tool=my_search)  # retrieve -> verify -> reply\n"
            "state = await graph.ainvoke({\"user_input\": request, \"client_profile\": profile,\n"
            "                             \"regulations\": [], \"compliance_result\": {},\n"
            "                             \"response\": \"\"})\n"
            "if not state[\"compliance_result\"][\"compliant\"]:\n"
            "    ...  # blocked or escalated: do not act"
        ),
    },
    {
        "framework": "LangChain",
        "extra": "regulog-integrations[langchain]",
        "code": (
            "from regulog_integrations.langchain import RegulogComplianceTool\n\n"
            "tool = RegulogComplianceTool(regulations=rules)  # a LangChain BaseTool for your agent\n"
            "result = await tool.ainvoke({\"scenario\": request, \"client_profile\": profile})\n"
            "result[\"verdict\"]  # released | blocked | escalated"
        ),
    },
    {
        "framework": "CrewAI",
        "extra": "regulog-integrations[crewai]",
        "code": (
            "from regulog_integrations.crewai import ComplianceCrew\n\n"
            "crew = ComplianceCrew(regulations=rules, llm=my_llm)  # agent with regulog's tools\n"
            "crew.kickoff(inputs={\"scenario\": request, \"client_profile\": profile})"
        ),
    },
    {
        "framework": "AutoGen",
        "extra": "regulog-integrations[autogen]",
        "code": (
            "from regulog_integrations.autogen import RegulogComplianceAssistant\n\n"
            "assistant = RegulogComplianceAssistant(model_client=my_client, regulations=rules)\n"
            "await assistant.agent.run(task=request)  # autogen-agentchat AssistantAgent"
        ),
    },
    {
        "framework": "Claude Agent SDK",
        "extra": "regulog-integrations[claude]",
        "code": (
            "from regulog_integrations.base import ComplianceGate\n"
            "from regulog_integrations.claude_sdk import (\n"
            "    RegulogAgentOptions, RegulogMcpServer, RegulogToolGuard)\n\n"
            "guard = RegulogToolGuard(ComplianceGate(regulations=rules, client_profile=profile),\n"
            "                         matcher=\"mcp__broker__place_order\")  # PreToolUse hook\n"
            "options = RegulogAgentOptions(mcp_server=RegulogMcpServer(regulations=rules),\n"
            "                              guard=guard).to_sdk_options()"
        ),
    },
    {
        "framework": "HTTP (any language)",
        "extra": "regulog-server",
        "code": (
            "curl -s localhost:8080/v1/verify -H 'content-type: application/json' -d '{\n"
            "  \"scenario\": \"Put £50,000 of my savings into Bitcoin\",\n"
            "  \"client_profile\": {\"knowledge_score\": 2, \"is_retail\": true},\n"
            "  \"rules\": [{\"id\": \"COBS_22_2_1R\", \"text\": \"...cryptoasset...\"}]}'"
        ),
    },
]


# ---------------------------------------------------------------------------
# carveout: the agent's tool call checked against a verbatim, hash-pinned pack
# ---------------------------------------------------------------------------


def carveout_available() -> bool:
    """True when regulog-carveout and carveout are both installed."""
    try:
        from regulog_carveout import carveout_available as _available
    except ImportError:
        return False
    return bool(_available())


def carveout_run(text: Optional[str] = None, *, require_approved: bool = False) -> Dict[str, Any]:
    """The launch scenario: an AI adviser's Bitcoin promotion, checked by carveout.

    Acme Wealth's ``send_promotion`` tool is wrapped by regulog's
    ``ComplianceGate`` with a ``CarveoutVerifier`` on ``uk-financial-promotion``
    (see :mod:`regulog_carveout.hero`). Returns the verdict with the verbatim
    provisions and carveout's ``decision_id``, the same check under carveout's
    default (``require_approved``), the tool call outcome, and a replay of the
    proof record. ``text`` replaces the drafted promotion.
    """
    if not carveout_available():
        raise MissingCapability(
            "regulog-carveout with carveout", "install regulog[carveout]: `uv sync "
            "--all-packages --all-extras` (carveout needs Python 3.10+)",
        )
    from regulog_carveout import CAVEAT, ONE_LINER, make_record, replay
    from regulog_carveout.hero import (
        HERO_DEPLOYMENT_FACTS,
        HERO_PACK,
        HERO_PROFILE,
        HERO_PROVISION,
        HERO_TEXT,
        hero_verifier,
    )

    draft = text if text is not None and text.strip() else HERO_TEXT
    verifier = hero_verifier(require_approved=require_approved)
    result = verifier.check(draft, HERO_PROFILE)
    record = make_record(result)
    default = hero_verifier(require_approved=True).check(draft, HERO_PROFILE)
    replayed = replay(record)

    tool_call: Dict[str, Any] = {"tool": "send_promotion", "args": {"message": draft},
                                 "ran": False, "reply": None}
    try:
        from regulog_integrations.base import ComplianceGate
    except ImportError:
        tool_call["reply"] = "(regulog-integrations is not installed)"
    else:
        sent: List[str] = []

        def send_promotion(message: str) -> str:
            sent.append(message)
            return f"SENT: {message}"

        gate = ComplianceGate(verifier=verifier, client_profile=HERO_PROFILE)
        tool_call["reply"] = gate.guard(send_promotion)(draft)
        tool_call["ran"] = bool(sent)

    out = result.to_dict()
    block = out["carveout"]
    provisions: List[Dict[str, Any]] = []
    for f in block.get("findings") or []:
        for p in f.get("provisions") or []:
            if p.get("text") and p["provision_id"] not in {q["provision_id"] for q in provisions}:
                provisions.append(p)
    return {
        "one_liner": ONE_LINER,
        "caveat": CAVEAT,
        "pack": HERO_PACK,
        "text": draft,
        "client_profile": HERO_PROFILE,
        "deployment_facts": HERO_DEPLOYMENT_FACTS,
        "require_approved": require_approved,
        "result": out,
        "decision_id": block.get("decision_id"),
        "pack_digest": block.get("pack_digest"),
        "provisions": provisions,
        # s21(1) and its limb (a): the provision text the verdict cites, verbatim.
        "quoted": [p for p in provisions
                   if p["provision_id"] in (HERO_PROVISION, HERO_PROVISION + "(a)")],
        "default_mode": {"require_approved": True, "verdict": default.verdict,
                         "carveout_verdict": default.carveout.get("verdict"),
                         "escalation_reasons": default.escalation_reasons},
        "tool_call": tool_call,
        "replay": {k: replayed[k] for k in ("reproduced", "decision_id_matches",
                                             "record_intact", "digests_match", "differences")},
        "record": record,
    }


# ---------------------------------------------------------------------------
# Ingestion: regulation text -> candidate rules -> Datalog skeletons
# ---------------------------------------------------------------------------

MAX_INGEST_CHARS = 20_000


def sample_excerpt() -> str:
    return (DATA_DIR / "cobs_excerpt.txt").read_text(encoding="utf-8")


def llm_available() -> bool:
    """True when an OpenAI key is set and regulog-llm[openai] is installed."""
    if not os.environ.get("OPENAI_API_KEY"):
        return False
    try:
        import openai  # noqa: F401
        import regulog_llm  # noqa: F401
    except ImportError:
        return False
    return True


def ingest(text: Optional[str] = None, *, mode: str = "offline") -> Dict[str, Any]:
    """Run the regulog-pipeline ingestion on a regulation excerpt.

    ``offline`` (default, no key): deterministic sentence extraction by
    ``PDFProcessorAgent`` and template Datalog skeletons by
    ``LogicSynthesizerAgent``. ``llm``: additionally asks an OpenAI model, via
    ``regulog_llm.OpenAIProofGenerator``, to write Datalog for the extracted rules
    (needs ``OPENAI_API_KEY``; the output must be reviewed before use).
    """
    try:
        from regulog_pipeline.agents.logic_synthesizer import LogicSynthesizerAgent
        from regulog_pipeline.agents.pdf_processor import PDFProcessorAgent
    except ImportError as exc:
        raise MissingCapability(
            "regulog-pipeline", "run `uv sync --all-packages` (or install regulog-pipeline)",
        ) from exc
    source = "bundled excerpt" if text is None else "your text"
    text = sample_excerpt() if text is None else text[:MAX_INGEST_CHARS]

    extractor = PDFProcessorAgent("PDFProcessorAgent")
    candidates = extractor.extract_rules_from_text(text, {"document_id": "excerpt"})
    synthesizer = LogicSynthesizerAgent()
    rules = []
    for c in candidates:
        template = synthesizer.synthesize_template(c["rule_id"], c["rule_text"])
        rules.append({
            "rule_id": c["rule_id"],
            "text": c["rule_text"],
            "rule_type": c["rule_type"],
            "section": c.get("section_reference", ""),
            "conditions": c.get("conditions", []),
            "entities": c.get("entities", []),
            "confidence": c.get("confidence"),
            "category": template["category"],
            "datalog_skeleton": template["datalog"],
        })
    out: Dict[str, Any] = {
        "source": source,
        "mode": "offline",
        "text": text,
        "steps": [
            "PDFProcessorAgent: split the text into sentences and keep those with a "
            "modal verb (must, shall, should, may), a principle marker or an "
            "evaluative adjective",
            "classify each candidate (obligation, prohibition, guidance, principle ...) "
            "and pull out its section reference, conditions and entities",
            "LogicSynthesizerAgent: map each rule to a category and emit a template "
            "Datalog skeleton",
        ],
        "rules": rules,
        "llm": None,
        "note": (
            "Offline mode uses deterministic extraction and generic templates; no LLM "
            "is involved. The skeletons show the shape of an encoding, not a reviewed "
            "one: compare them with the hand-written rules in the sample packs."
        ),
    }
    if mode == "llm":
        out["llm"] = _ingest_with_llm(rules)
    return out


def _ingest_with_llm(rules: List[Dict[str, Any]]) -> Dict[str, Any]:
    from regulog_core.model_endpoint import local_endpoint

    model = os.environ.get("REGULOG_LLM_MODEL")
    if local_endpoint(os.environ.get("OPENAI_BASE_URL", "")) and not (model or "").strip():
        return {"ran": False, "reason": "Set REGULOG_LLM_MODEL for local LLM mode"}
    if not llm_available():
        return {"ran": False,
                "reason": "set OPENAI_API_KEY and install regulog-llm[openai] to use LLM mode"}
    from regulog_llm.openai import OpenAIProofGenerator
    from regulog_runtime.proof_generator import ProofGenerationContext

    generator = OpenAIProofGenerator(**({"model": model} if model else {}))
    context = ProofGenerationContext(
        scenario={"description": "Encode these extracted rules for a retail client check"},
        regulations=[{"id": r["rule_id"], "text": r["text"]} for r in rules],
        client_profile={"is_retail": True},
    )
    try:
        proof = _run_sync(generator.generate_proof(context))
    except Exception as exc:  # network, quota, parse errors
        return {"ran": False, "reason": f"LLM call failed: {type(exc).__name__}"}
    return {
        "ran": True,
        "model": generator.model,
        "datalog": proof.datalog_code.rules,
        "warning": "LLM output: review it before relying on it.",
    }


__all__ = [
    "ADAPTER_SNIPPETS",
    "MAX_INGEST_CHARS",
    "MissingCapability",
    "adapter_run",
    "carveout_available",
    "carveout_run",
    "ingest",
    "llm_available",
    "profile_from_dict",
    "retrieve",
    "run_request",
    "run_scenario",
    "sample_excerpt",
]
