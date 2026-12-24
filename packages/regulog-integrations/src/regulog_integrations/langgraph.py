"""LangGraph integration for regulog.

Provides pre-built graph nodes and a complete compliance workflow.
From the regulog checkout root: `uv sync --frozen --package regulog-integrations --extra langgraph`
"""

from typing import Dict, Any, List, Optional, TypedDict

from regulog_core import ComplianceVerifier
from regulog_integrations._search import SearchTool, default_search_tool

from regulog_integrations.base import error_payload, verify_payload

try:
    from langgraph.graph import StateGraph, END
    LANGGRAPH_AVAILABLE = True
except ImportError:
    LANGGRAPH_AVAILABLE = False
    StateGraph = None
    END = None


class _OptionalComplianceState(TypedDict, total=False):
    top_k: int


class ComplianceState(_OptionalComplianceState):
    """State schema for the compliance graph."""
    user_input: str
    client_profile: Dict[str, Any]
    regulations: List[Dict[str, Any]]
    compliance_result: Dict[str, Any]
    response: str


class ComplianceGraphBuilder:
    """Builds a LangGraph state machine for compliance verification."""

    def __init__(
        self,
        search_tool: Optional[SearchTool] = None,
        verifier: Optional[ComplianceVerifier] = None,
        top_k: int = 5,
    ):
        if not LANGGRAPH_AVAILABLE:
            raise ImportError(
                "LangGraph is not installed. From the regulog checkout root, run: "
                "uv sync --frozen --package regulog-integrations --extra langgraph"
            )
        self.search_tool = search_tool or default_search_tool("langgraph")
        self.verifier = verifier or ComplianceVerifier()
        self.top_k = top_k

    def build(self) -> Any:
        """Build and compile the compliance graph."""
        builder = StateGraph(ComplianceState)

        async def regulation_search_node(state: ComplianceState) -> ComplianceState:
            """Retrieve relevant regulations.

            A search error is recorded, not raised: the verify node then fails
            closed with an ``escalated`` verdict that names the error.
            """
            try:
                results = await self.search_tool.search(
                    state["user_input"],
                    top_k=state.get("top_k", self.top_k),
                    domain="financial_services",
                )
            except Exception as exc:
                state["regulations"] = []
                state["compliance_result"] = error_payload(
                    f"regulation search failed: {type(exc).__name__}: {exc}"
                )
                return state
            state["regulations"] = [
                {
                    "id": r.id,
                    "title": r.title,
                    "text": r.text,
                    "domain": r.domain,
                    "authority": r.authority,
                }
                for r in results
            ]
            state["compliance_result"] = {}
            return state

        async def compliance_verify_node(state: ComplianceState) -> ComplianceState:
            """Run compliance verification (never raises; fails closed)."""
            if (state.get("compliance_result") or {}).get("escalation_reasons"):
                return state  # the search node already failed closed
            payload = await verify_payload(
                self.verifier,
                state["user_input"],
                state.get("client_profile") or {},
                state.get("regulations") or [],
            )
            # The verifier was handed the retrieved regulations directly, so
            # record here which ones retrieval returned (issue #1).
            payload["regulations_retrieved"] = [r["id"] for r in state.get("regulations") or []]
            state["compliance_result"] = payload
            return state

        def response_format_node(state: ComplianceState) -> ComplianceState:
            """Format grounded response."""
            result = state["compliance_result"]
            lines = []
            if result["compliant"]:
                lines.append("This investment appears compliant based on current regulations.")
            elif result.get("verdict") == "escalated":
                lines.append("I cannot recommend this yet: it needs review by a person.")
                for reason in result.get("escalation_reasons") or []:
                    lines.append(f"  - {reason}")
            else:
                lines.append("I cannot recommend this investment.")
                for v in result["violations"]:
                    ids = v.get("regulation_ids") or result.get("regulations_cited") or []
                    cite = f"[{', '.join(ids)}] " if ids else ""
                    lines.append(f"  - {cite}{v['message']}")
            lines.append(f"Proof ID: {result['proof_id']}")
            state["response"] = "\n".join(lines)
            return state

        builder.add_node("regulation_search", regulation_search_node)
        builder.add_node("compliance_verify", compliance_verify_node)
        builder.add_node("response_format", response_format_node)

        builder.set_entry_point("regulation_search")
        builder.add_edge("regulation_search", "compliance_verify")
        builder.add_edge("compliance_verify", "response_format")
        builder.add_edge("response_format", END)

        return builder.compile()


def build_compliance_graph(
    search_tool: Optional[SearchTool] = None,
    verifier: Optional[ComplianceVerifier] = None,
    top_k: int = 5,
) -> Any:
    """Return a compiled compliance StateGraph.

    Retrieve up to ``top_k`` regulations by default. A ``top_k`` key in the
    graph state overrides this limit for that invocation.

    Usage:
        graph = build_compliance_graph()
        result = await graph.ainvoke({
            "user_input": "I want to invest in Bitcoin",
            "client_profile": {"knowledge_score": 2, "is_retail": True},
            "regulations": [],
            "compliance_result": {},
            "response": "",
        })
        print(result["response"])
    """
    builder = ComplianceGraphBuilder(search_tool=search_tool, verifier=verifier, top_k=top_k)
    return builder.build()
