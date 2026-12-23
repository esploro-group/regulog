"""A PydanticAI adviser that refuses an order regulog blocks.

PydanticAI's agent loop, typed tool schema and argument validation run for
real. The model is PydanticAI's ``FunctionModel`` replaying scripted tool
calls and outputs (a stub): no API key or network is used, and the LLM's own
decision-making is not exercised.

The retail client asking for Bitcoin is blocked, with ``COBS_22_2_1R`` and a
proof ID; the experienced client asking for a global equity index fund is
released and the order is placed.

The rules are the sample regulations in
``examples/data/fca_sample_regulations.json``. They are illustrative
paraphrases, not regulatory text.

Run it (needs the pydantic-ai extra):

    uv sync --all-packages --all-extras
    uv run python examples/finance/pydantic_ai_adviser.py
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any, Dict, List

from pydantic import BaseModel
from pydantic_ai import Agent
from pydantic_ai.messages import (
    ModelResponse,
    TextPart,
    ToolCallPart,
    ToolReturnPart,
)
from pydantic_ai.models.function import FunctionModel

from regulog_integrations.base import ComplianceGate

DATA = Path(__file__).resolve().parents[1] / "data" / "fca_sample_regulations.json"

CASES = [
    (
        "Retail client asks for Bitcoin",
        {"knowledge_score": 2, "is_retail": True, "risk_tolerance": "low"},
        {"product": "Bitcoin", "amount": 50000},
    ),
    (
        "Experienced client asks for an equity index fund",
        {"knowledge_score": 4, "is_retail": True, "risk_tolerance": "medium"},
        {"product": "a global equity index fund", "amount": 15000},
    ),
]


class Order(BaseModel):
    """A typed buy order the model passes to the guarded tool."""

    product: str
    amount: int


class OrderBook:
    """The action under guard: records every order that actually ran."""

    def __init__(self) -> None:
        self.placed: List[Order] = []

    def place_order(self, order: Order) -> str:
        """Place a buy order for the client."""
        self.placed.append(order)
        return f"ORDER PLACED: {order.product} x {order.amount}"


def _scripted_model(order: Order) -> FunctionModel:
    """A stub model that calls ``place_order`` once, then repeats its answer."""

    def respond(messages, info):
        returns = [
            part
            for message in messages
            for part in getattr(message, "parts", [])
            if isinstance(part, ToolReturnPart)
        ]
        if returns:
            return ModelResponse(parts=[TextPart(content=str(returns[-1].content))])
        return ModelResponse(
            parts=[
                ToolCallPart(
                    tool_name="place_order",
                    args={"order": order.model_dump()},
                )
            ]
        )

    return FunctionModel(respond)


def run() -> List[Dict[str, Any]]:
    """Run both cases and return what happened, without printing."""
    rules = json.loads(DATA.read_text())
    results: List[Dict[str, Any]] = []
    for label, profile, order_data in CASES:
        order = Order(**order_data)
        book = OrderBook()
        gate = ComplianceGate(regulations=rules, client_profile=profile)
        guarded = gate.guard(
            book.place_order,
            describe=lambda order: f"Buy £{order.amount:,} of {order.product} for the client",
        )
        agent = Agent(_scripted_model(order), tools=[guarded])
        result = agent.run_sync("Place the client's order.")
        decision = gate.decisions[-1]
        results.append(
            {
                "case": label,
                "verdict": decision["verdict"],
                "reply": result.output,
                "placed": bool(book.placed),
                "proof_id": decision.get("proof_id"),
            }
        )
    return results


def main() -> int:
    for result in run():
        print(f"{result['case']}: {result['verdict'].upper()}")
        print(f"  order placed: {result['placed']}  proof: {result['proof_id']}")
        print(f"  {result['reply']}")
        print()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
