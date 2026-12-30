"""Offline compliance gate around a stub ``place_order`` tool via ``RegulogMcpServer``.

Runs completely offline with no API key and no network access:

1. Exposes regulog's MCP tool suite through :class:`RegulogMcpServer` using a
   bundled offline FCA sample regulation set (no external vector store or LLM
   needed).
2. Wraps a stub ``place_order`` tool so every order goes through
   ``compliance_verify`` first and blocked orders never reach ``place_order``.
3. Demonstrates one blocked order (retail novice buying Bitcoin) and one
   allowed order (experienced client buying a global equity index fund),
   persisting and cryptographically verifying both proof records via
   ``regulog_core``.

Run from the repository root::

    uv run python examples/finance/claude_sdk_order_gate.py
"""

from __future__ import annotations

import asyncio
import json
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
from typing import Any, Callable, Dict, List, Optional

from regulog_core import (
    content_hash_rule_pack,
    make_proof_record,
    read_proof,
    verify_record,
    write_proof,
)
from regulog_integrations.claude_sdk import RegulogMcpServer

DATA_PATH = Path(__file__).resolve().parents[1] / "data" / "fca_sample_regulations.json"


class _OfflineRuleSearch:
    """Minimal offline search_tool returning bundled sample regulations."""

    def __init__(self, regulations: List[Dict[str, Any]]) -> None:
        self._items = [SimpleNamespace(**rule) for rule in regulations]

    async def search(
        self,
        query: str,
        top_k: int = 5,
        domain: Optional[str] = None,
    ) -> List[SimpleNamespace]:
        del query
        items = self._items
        if domain:
            items = [item for item in items if getattr(item, "domain", None) == domain]
        return items[:top_k]


def make_order_gate(
    regulations: List[Dict[str, Any]],
    proof_dir: Path,
    place_order_fn: Callable[[str, int], Dict[str, Any]],
) -> Callable[[str, int, Dict[str, Any]], Any]:
    """Build an async ``place_order`` wrapper gated by ``RegulogMcpServer``."""
    server = RegulogMcpServer(
        search_tool=_OfflineRuleSearch(regulations),
        regulations=regulations,
    )
    compliance_verify = server.get_tools()["compliance_verify"]
    pack_digest = content_hash_rule_pack(regulations=regulations)

    async def guarded_place_order(
        product: str,
        amount: int,
        client_profile: Dict[str, Any],
    ) -> Dict[str, Any]:
        scenario = f"Buy £{amount:,} of {product} for the client"
        verdict = await compliance_verify(
            scenario=scenario,
            client_profile=client_profile,
        )

        record = make_proof_record(
            inputs={
                "scenario": scenario,
                "client_profile": client_profile,
                "order": {"product": product, "amount": amount},
            },
            verdict=verdict,
            rule_pack_digests={"fca_sample": pack_digest},
            proof_id=verdict.get("proof_id"),
        )
        proof_path = write_proof(record, proof_dir)
        proof_verified = verify_record(read_proof(proof_path)) is True
        if not proof_verified:
            raise RuntimeError(f"Proof verification failed for {proof_path}")

        allowed = verdict.get("compliant") is True and verdict.get("verdict") == "released"
        order_result = place_order_fn(product, amount) if allowed else None

        return {
            "allowed": allowed,
            "verdict": verdict,
            "order_result": order_result,
            "proof_path": proof_path,
            "proof_verified": proof_verified,
        }

    return guarded_place_order


async def run_demo(proof_dir: Optional[Path] = None) -> Dict[str, Any]:
    """Execute one blocked order and one allowed order, returning both outcomes."""
    regulations = json.loads(DATA_PATH.read_text(encoding="utf-8"))
    placed_orders: List[Dict[str, Any]] = []

    def stub_place_order(product: str, amount: int) -> Dict[str, Any]:
        order = {"product": product, "amount": amount, "status": "executed"}
        placed_orders.append(order)
        return order

    with TemporaryDirectory(prefix="regulog-claude-sdk-proofs-") as tmp:
        target_dir = proof_dir if proof_dir is not None else Path(tmp)
        guarded_place_order = make_order_gate(regulations, target_dir, stub_place_order)

        blocked = await guarded_place_order(
            product="Bitcoin",
            amount=50_000,
            client_profile={"knowledge_score": 2, "is_retail": True},
        )
        allowed = await guarded_place_order(
            product="a global equity index fund",
            amount=15_000,
            client_profile={"knowledge_score": 4, "is_retail": True},
        )

    return {
        "blocked": blocked,
        "allowed": allowed,
        "placed_orders": placed_orders,
    }


def _print_outcome(label: str, outcome: Dict[str, Any]) -> None:
    verdict = outcome["verdict"]
    cited = ", ".join(verdict.get("regulations_cited") or []) or "none"
    print(
        f"[{label}] verdict={verdict['verdict'].upper()} "
        f"compliant={verdict['compliant']} "
        f"cited={cited} "
        f"proof_id={verdict['proof_id']} "
        f"proof_verified={outcome['proof_verified']} "
        f"order_executed={outcome['order_result'] is not None}"
    )


def main() -> int:
    results = asyncio.run(run_demo())
    _print_outcome("ORDER 1 (Bitcoin, retail novice)", results["blocked"])
    _print_outcome("ORDER 2 (Equity index fund, experienced)", results["allowed"])
    print(f"Total stub place_order calls executed: {len(results['placed_orders'])}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
