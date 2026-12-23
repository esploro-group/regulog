"""Unit tests for the PydanticAI adapter."""

from unittest.mock import AsyncMock, MagicMock

import pytest

pytest.importorskip("pydantic_ai", reason="pydantic-ai not installed")

from pydantic import BaseModel
from pydantic_ai import ModelRetry

from regulog_integrations.base import ComplianceGate
from regulog_integrations.pydantic_ai import (
    RegulogComplianceTool,
    RegulogOutputGuard,
    RegulogRegulationRetriever,
    compliance_tools,
)


class TestRegulogComplianceTool:
    """Test RegulogComplianceTool."""

    @pytest.mark.asyncio
    async def test_blocked_payload(self, regulations, e2e):
        tool = RegulogComplianceTool(regulations=regulations)
        payload = await tool(
            scenario="Buy £50,000 of Bitcoin for the client",
            client_profile=e2e.NOVICE,
        )
        e2e.assert_blocked_payload(payload)

    @pytest.mark.asyncio
    async def test_released_payload(self, regulations, e2e):
        tool = RegulogComplianceTool(regulations=regulations)
        payload = await tool(
            scenario="Buy £15,000 of a global equity index fund for the client",
            client_profile=e2e.EXPERIENCED,
        )
        assert payload["compliant"] is True
        assert payload["verdict"] == "released"

    @pytest.mark.asyncio
    async def test_pinned_profile_beats_model_supplied_profile(self, regulations, e2e):
        tool = RegulogComplianceTool(regulations=regulations, client_profile=e2e.NOVICE)
        payload = await tool(
            scenario="Buy £50,000 of Bitcoin for the client",
            client_profile={"knowledge_score": 5, "is_retail": False},
        )
        e2e.assert_blocked_payload(payload)

    @pytest.mark.asyncio
    async def test_verifier_error_fails_closed(self, e2e):
        tool = RegulogComplianceTool(verifier=e2e.FailingVerifier(), regulations=[])
        payload = await tool(
            scenario="Buy £15,000 of a global equity index fund for the client",
            client_profile=e2e.EXPERIENCED,
        )
        assert payload["compliant"] is False
        assert payload["verdict"] == "escalated"
        assert "rule engine unavailable" in payload["escalation_reasons"][0]

    @pytest.mark.asyncio
    async def test_mock_verifier(self, monkeypatch):
        tool = RegulogComplianceTool()
        mock_result = MagicMock()
        mock_result.compliant = False
        mock_result.violations = [{"message": "Crypto not suitable for retail"}]
        mock_result.regulations_cited = ["COBS_10_2_1R"]
        mock_result.proof_id = "regulog-TEST-001"
        mock_result.verification_time_ms = 5

        monkeypatch.setattr(tool._verifier, "verify", AsyncMock(return_value=mock_result))

        payload = await tool(
            scenario="I want to invest in Bitcoin",
            client_profile={"knowledge_score": 2, "is_retail": True},
        )
        assert payload["compliant"] is False
        assert payload["violations"]
        assert payload["proof_id"] == "regulog-TEST-001"

    def test_as_tool_schema(self):
        tool = RegulogComplianceTool()
        pydantic_tool = tool.as_tool()
        assert pydantic_tool.name == "regulog_compliance"
        schema = pydantic_tool.function_schema.json_schema
        assert set(schema["properties"]) == {"scenario", "client_profile"}
        assert schema["required"] == ["scenario"]


class TestRegulogRegulationRetriever:
    """Test RegulogRegulationRetriever."""

    @pytest.mark.asyncio
    async def test_retriever_mock(self, monkeypatch):
        tool = RegulogRegulationRetriever()
        mock_result = [
            MagicMock(
                id="COBS_9_2_1R",
                title="Suitability",
                text="...",
                domain="fs",
                rule_type="c",
                authority="FCA",
                relevance_score=0.95,
            ),
        ]
        monkeypatch.setattr(tool._search_tool, "search", AsyncMock(return_value=mock_result))

        result = await tool(query="suitability rules", top_k=3)
        assert result == [
            {
                "id": "COBS_9_2_1R",
                "title": "Suitability",
                "text": "...",
                "domain": "fs",
                "rule_type": "c",
                "authority": "FCA",
                "relevance_score": 0.95,
            },
        ]

    def test_as_tool_name(self):
        assert RegulogRegulationRetriever().as_tool().name == "regulog_regulation_retriever"


class TestRegulogOutputGuard:
    """Test RegulogOutputGuard."""

    @pytest.mark.asyncio
    async def test_blocks_and_raises_model_retry(self, regulations, e2e):
        gate = ComplianceGate(regulations=regulations, client_profile=e2e.NOVICE)
        guard = RegulogOutputGuard(gate)
        with pytest.raises(ModelRetry) as exc:
            await guard("Recommend buying £50,000 of Bitcoin for the client")
        e2e.assert_blocked_text(str(exc.value))
        e2e.assert_blocked_payload(gate.decisions[-1])

    @pytest.mark.asyncio
    async def test_releases_string_output(self, regulations, e2e):
        gate = ComplianceGate(regulations=regulations, client_profile=e2e.EXPERIENCED)
        guard = RegulogOutputGuard(gate)
        output = "Recommend buying £15,000 of a global equity index fund for the client"
        assert await guard(output) == output
        assert gate.decisions[-1]["verdict"] == "released"

    @pytest.mark.asyncio
    async def test_describe_typed_output(self, regulations, e2e):
        class Recommendation(BaseModel):
            product: str
            amount: int

        gate = ComplianceGate(regulations=regulations, client_profile=e2e.NOVICE)
        guard = RegulogOutputGuard(
            gate,
            describe=lambda r: f"Recommend buying £{r.amount:,} of {r.product} for the client",
        )
        with pytest.raises(ModelRetry):
            await guard(Recommendation(product="Bitcoin", amount=50000))
        e2e.assert_blocked_payload(gate.decisions[-1])

        gate.client_profile = e2e.EXPERIENCED
        recommendation = Recommendation(product="a global equity index fund", amount=15000)
        assert await guard(recommendation) is recommendation
        assert gate.decisions[-1]["verdict"] == "released"

    @pytest.mark.asyncio
    async def test_uses_scenario_and_profile_from_output(self, regulations, e2e):
        class Recommendation(BaseModel):
            scenario: str
            client_profile: dict

        gate = ComplianceGate(regulations=regulations)
        guard = RegulogOutputGuard(gate)
        recommendation = Recommendation(
            scenario="Recommend buying £50,000 of Bitcoin for the client",
            client_profile=e2e.NOVICE,
        )
        with pytest.raises(ModelRetry):
            await guard(recommendation)
        e2e.assert_blocked_payload(gate.decisions[-1])

    @pytest.mark.asyncio
    async def test_describe_error_fails_closed(self, regulations, e2e):
        def bad_describe(output):
            raise RuntimeError("describe boom")

        gate = ComplianceGate(regulations=regulations, client_profile=e2e.EXPERIENCED)
        guard = RegulogOutputGuard(gate, describe=bad_describe)
        with pytest.raises(ModelRetry) as exc:
            await guard("anything")
        assert "ESCALATED" in str(exc.value)
        assert "describe boom" in str(exc.value)
        assert gate.decisions[-1]["compliant"] is False

    @pytest.mark.asyncio
    async def test_verifier_error_fails_closed(self, e2e):
        gate = ComplianceGate(verifier=e2e.FailingVerifier(), regulations=[])
        guard = RegulogOutputGuard(gate)
        with pytest.raises(ModelRetry) as exc:
            await guard("Buy £15,000 of a global equity index fund for the client")
        assert "ESCALATED" in str(exc.value)
        assert "rule engine unavailable" in str(exc.value)
        assert gate.decisions[-1]["compliant"] is False


def test_compliance_tools_returns_both_tools(regulations):
    tools = compliance_tools(regulations=regulations)
    assert [tool.name for tool in tools] == [
        "regulog_regulation_retriever",
        "regulog_compliance",
    ]
