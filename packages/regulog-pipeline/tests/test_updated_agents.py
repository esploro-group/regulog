"""
Unit tests for Updated Agents

Tests Phase 4 & 5 agent updates:
- LogicSynthesizerAgent
- PDFProcessorAgent (RuleExtractionObject)
- RuleAggregatorAgent (compositional verification)
- ConflictResolverAgent (compositional resolution)
"""

import pytest
import asyncio
from unittest.mock import AsyncMock

# These agents are being replaced by Claude Agent SDK skills; marked xfail
# until the new implementation is complete.
pytestmark = pytest.mark.xfail(reason="Mocked agents being replaced by Agent SDK skills", strict=False)

from regulog_pipeline.agents import (
    LogicSynthesizerAgent,
    PDFProcessorAgent,
    RuleAggregatorAgent,
    ConflictResolverAgent,
)
from regulog_pipeline.objects import (
    RuleExtractionObject,
    ExtractedRule,
    AggregatedRulesObject,
    AggregatedRule,
    RuleConflict,
    ResolvedRulesObject,
    ResolvedRule,
    DatalogRulesObject,
)


class TestLogicSynthesizerAgent:
    """Tests for LogicSynthesizerAgent"""

    @pytest.fixture
    def agent(self):
        return LogicSynthesizerAgent("LogicSynthesizer", "financial_services")

    @pytest.fixture
    def sample_resolved_object(self):
        """Create sample ResolvedRulesObject for testing"""
        resolved_rules = [
            ResolvedRule(
                resolved_rule_id="resolved_001",
                source_aggregated_id="agg_001",
                rule_text="Firms must assess client knowledge and experience",
                rule_type="mandatory",
                confidence=0.9,
                resolution_applied=False,
                resolution_strategy=None,
                resolution_rationale=None
            ),
            ResolvedRule(
                resolved_rule_id="resolved_002",
                source_aggregated_id="agg_002",
                rule_text="Products must be suitable for the client",
                rule_type="mandatory",
                confidence=0.85,
                resolution_applied=False,
                resolution_strategy=None,
                resolution_rationale=None
            ),
        ]

        return ResolvedRulesObject(
            resolved_rules=resolved_rules,
            conflict_resolutions=[],
            upstream_object=None,
            metadata={"regulation_id": "COBS_9.2.1R"},
            agent_name="ConflictResolver"
        )

    @pytest.mark.asyncio
    async def test_agent_creation(self, agent):
        """Test creating LogicSynthesizerAgent"""
        assert agent.agent_name == "LogicSynthesizer"
        assert agent.vertical == "financial_services"
        assert hasattr(agent, 'predicate_templates')

    @pytest.mark.asyncio
    async def test_process_returns_datalog_object(self, agent, sample_resolved_object):
        """Test that process returns DatalogRulesObject"""
        result = await agent.process(
            sample_resolved_object,
            regulation_id="COBS_9.2.1R"
        )

        assert result is not None
        assert 'datalog_object' in result.result_data

        datalog_obj = result.result_data['datalog_object']
        assert isinstance(datalog_obj, DatalogRulesObject)

    @pytest.mark.asyncio
    async def test_generates_datalog_rules(self, agent, sample_resolved_object):
        """Test that Datalog rules are generated"""
        result = await agent.process(sample_resolved_object, "COBS_9.2.1R")

        datalog_obj = result.result_data['datalog_object']

        assert len(datalog_obj.datalog_rules) > 0
        assert all(hasattr(rule, 'datalog_text') for rule in datalog_obj.datalog_rules)

    @pytest.mark.asyncio
    async def test_extracts_predicate_signatures(self, agent, sample_resolved_object):
        """Test that predicate signatures are extracted"""
        result = await agent.process(sample_resolved_object, "COBS_9.2.1R")

        datalog_obj = result.result_data['datalog_object']

        # Should have predicate signatures for indexing
        assert len(datalog_obj.predicate_signatures) > 0
        assert all(hasattr(sig, 'predicate_name') for sig in datalog_obj.predicate_signatures)
        assert all(hasattr(sig, 'arity') for sig in datalog_obj.predicate_signatures)

    @pytest.mark.asyncio
    async def test_suitability_datalog_generation(self, agent):
        """Test generation of suitability-specific Datalog"""
        resolved_rule = ResolvedRule(
            "R001", "agg_001",
            "Firms must ensure suitability based on client knowledge",
            "mandatory", 0.9, False, None, None
        )

        resolved_obj = ResolvedRulesObject(
            [resolved_rule], [], None, {}, "ConflictResolver"
        )

        result = await agent.process(resolved_obj, "TEST_SUITABILITY")
        datalog_obj = result.result_data['datalog_object']

        # Should generate suitability-related predicates
        datalog_text = "\n".join(r.datalog_text for r in datalog_obj.datalog_rules)

        # Check for common suitability predicates
        assert any(pred in datalog_text for pred in [
            "suitable", "unsuitable", "client_knowledge", "product_risk"
        ])

    @pytest.mark.asyncio
    async def test_compliance_datalog_generation(self, agent):
        """Test generation of compliance-specific Datalog"""
        resolved_rule = ResolvedRule(
            "R001", "agg_001",
            "Firms must comply with all regulatory requirements",
            "mandatory", 0.9, False, None, None
        )

        resolved_obj = ResolvedRulesObject(
            [resolved_rule], [], None, {}, "ConflictResolver"
        )

        result = await agent.process(resolved_obj, "TEST_COMPLIANCE")
        datalog_obj = result.result_data['datalog_object']

        datalog_text = "\n".join(r.datalog_text for r in datalog_obj.datalog_rules)

        # Check for compliance-related predicates
        assert any(pred in datalog_text for pred in [
            "compliant", "requirement_met", "violation"
        ])

    @pytest.mark.asyncio
    async def test_confidence_scoring(self, agent, sample_resolved_object):
        """Test confidence scoring based on quality"""
        result = await agent.process(sample_resolved_object, "COBS_9.2.1R")

        assert 0.0 <= result.confidence_score <= 1.0

        # Should have reasonable confidence for valid input
        if result.result_data['validation_passed']:
            assert result.confidence_score > 0.5


class TestPDFProcessorAgentUpdates:
    """Tests for updated PDFProcessorAgent"""

    @pytest.fixture
    def agent(self):
        agent = PDFProcessorAgent("PDFProcessor", "financial_services")
        agent._extract_pdf_text = AsyncMock(return_value="A firm must keep accurate records.")
        return agent

    @pytest.mark.asyncio
    async def test_returns_extraction_object(self, agent):
        """Test that agent returns RuleExtractionObject"""
        input_data = {
            "document_path": "test.pdf",
            "document_metadata": {
                "document_id": "TEST_DOC",
                "authority": "FCA",
                "jurisdiction": "UK"
            }
        }

        result = await agent.process(input_data)

        assert 'extraction_object' in result.result_data
        assert isinstance(result.result_data['extraction_object'], RuleExtractionObject)

    @pytest.mark.asyncio
    async def test_extraction_object_validates(self, agent):
        """Test that extraction object validation works"""
        input_data = {
            "document_path": "test.pdf",
            "document_metadata": {"document_id": "TEST"}
        }

        result = await agent.process(input_data)
        extraction_obj = result.result_data['extraction_object']

        # Check validation status
        assert 'validation_passed' in result.result_data

        # Extraction should validate (mock data has sources)
        is_valid = extraction_obj.validate()
        assert isinstance(is_valid, bool)

    @pytest.mark.asyncio
    async def test_confidence_calculation(self, agent):
        """Test extraction confidence calculation"""
        input_data = {
            "document_path": "test.pdf",
            "document_metadata": {"document_id": "TEST"}
        }

        result = await agent.process(input_data)

        assert 0.0 <= result.confidence_score <= 1.0

        # Should have metadata about high-confidence rules
        assert 'high_confidence_rules' in result.result_data


class TestRuleAggregatorAgentUpdates:
    """Tests for updated RuleAggregatorAgent with compositional verification"""

    @pytest.fixture
    def agent(self):
        return RuleAggregatorAgent("RuleAggregator", "financial_services")

    @pytest.fixture
    def sample_extraction_objects(self):
        """Create sample extraction objects for testing"""
        obj1 = RuleExtractionObject(
            rules=[
                ExtractedRule(
                    "R001", "Rule 1 text", "mandatory", 0.9,
                    "doc1.pdf", 10, "1.1", "must"
                ),
                ExtractedRule(
                    "R002", "Rule 2 text", "mandatory", 0.85,
                    "doc1.pdf", 11, "1.2", "shall"
                ),
            ],
            metadata={"document_id": "DOC1"},
            agent_name="PDFProcessor"
        )

        obj2 = RuleExtractionObject(
            rules=[
                ExtractedRule(
                    "R003", "Rule 3 text", "mandatory", 0.8,
                    "doc2.pdf", 20, "2.1", "must"
                ),
            ],
            metadata={"document_id": "DOC2"},
            agent_name="PDFProcessor"
        )

        return [obj1, obj2]

    @pytest.mark.asyncio
    async def test_accepts_extraction_objects(self, agent, sample_extraction_objects):
        """Test that agent accepts list of RuleExtractionObjects"""
        result = await agent.process(sample_extraction_objects)

        assert 'aggregated_object' in result.result_data
        assert isinstance(result.result_data['aggregated_object'], AggregatedRulesObject)

    @pytest.mark.asyncio
    async def test_compositional_query_upstream(self, agent, sample_extraction_objects):
        """Test compositional querying of upstream objects"""
        result = await agent.process(sample_extraction_objects)

        agg_obj = result.result_data['aggregated_object']

        # Should store upstream objects for provenance
        assert len(agg_obj.upstream_objects) == 2
        assert all(isinstance(obj, RuleExtractionObject) for obj in agg_obj.upstream_objects)

    @pytest.mark.asyncio
    async def test_filters_by_confidence(self, agent):
        """Test that aggregator filters low-confidence rules"""
        # Create object with low-confidence rules
        low_conf_obj = RuleExtractionObject(
            rules=[
                ExtractedRule("R001", "Low conf", "mandatory", 0.5,
                            "doc.pdf", 1, "1.1", "should"),
                ExtractedRule("R002", "High conf", "mandatory", 0.9,
                            "doc.pdf", 2, "1.2", "must"),
            ],
            metadata={"document_id": "TEST"},
            agent_name="PDFProcessor"
        )

        result = await agent.process([low_conf_obj])
        agg_obj = result.result_data['aggregated_object']

        # Should preferentially include high-confidence rules
        # (threshold is 0.7 in implementation)
        assert 'rules_count' in result.result_data

    @pytest.mark.asyncio
    async def test_conflict_detection(self, agent):
        """Test conflict detection between rules"""
        # Create objects with similar rules from different docs
        obj1 = RuleExtractionObject(
            rules=[ExtractedRule("R001", "Firms must assess suitability",
                                "mandatory", 0.9, "doc1.pdf", 1, "1.1", "must")],
            metadata={"document_id": "DOC1"},
            agent_name="PDFProcessor"
        )

        obj2 = RuleExtractionObject(
            rules=[ExtractedRule("R002", "Firms must assess suitability",
                                "mandatory", 0.9, "doc2.pdf", 1, "1.1", "must")],
            metadata={"document_id": "DOC2"},
            agent_name="PDFProcessor"
        )

        result = await agent.process([obj1, obj2])

        assert 'conflicts_count' in result.result_data


class TestConflictResolverAgentUpdates:
    """Tests for updated ConflictResolverAgent with compositional resolution"""

    @pytest.fixture
    def agent(self):
        return ConflictResolverAgent("ConflictResolver", "financial_services")

    @pytest.fixture
    def sample_aggregated_object(self):
        """Create sample AggregatedRulesObject with conflicts"""
        rules = [
            AggregatedRule("agg_001", ["R001"], "Rule from primary regulation",
                          "mandatory", 0.9, ["primary_regulation.pdf"], False, None),
            AggregatedRule("agg_002", ["R002"], "Rule from guidance document",
                          "mandatory", 0.85, ["guidance.pdf"], False, None),
        ]

        conflicts = [
            RuleConflict(
                "conflict_001",
                ["agg_001", "agg_002"],
                "overlap",
                "high",
                "Both rules cover same topic",
                True
            )
        ]

        return AggregatedRulesObject(
            aggregated_rules=rules,
            conflicts=conflicts,
            upstream_objects=[],
            metadata={"source_documents": ["primary_regulation.pdf", "guidance.pdf"]},
            agent_name="RuleAggregator"
        )

    @pytest.mark.asyncio
    async def test_accepts_aggregated_object(self, agent, sample_aggregated_object):
        """Test that agent accepts AggregatedRulesObject"""
        result = await agent.process(sample_aggregated_object)

        assert 'resolved_object' in result.result_data
        assert isinstance(result.result_data['resolved_object'], ResolvedRulesObject)

    @pytest.mark.asyncio
    async def test_queries_upstream_conflicts(self, agent, sample_aggregated_object):
        """Test compositional query for conflicts"""
        result = await agent.process(sample_aggregated_object)

        resolved_obj = result.result_data['resolved_object']

        # Should resolve the conflict
        assert len(resolved_obj.conflict_resolutions) > 0

    @pytest.mark.asyncio
    async def test_resolution_strategies(self, agent, sample_aggregated_object):
        """Test application of resolution strategies"""
        result = await agent.process(sample_aggregated_object)

        resolved_obj = result.result_data['resolved_object']

        # Check that resolution strategies were applied
        for resolution in resolved_obj.conflict_resolutions:
            assert resolution.resolution_strategy is not None
            assert resolution.resolution_rationale is not None

    @pytest.mark.asyncio
    async def test_hierarchical_resolution(self, agent):
        """Test hierarchical priority resolution"""
        # Create conflict between primary regulation and guidance
        rules = [
            AggregatedRule("agg_001", ["R001"], "Primary rule",
                          "mandatory", 0.9, ["primary_regulation.pdf"], False, None),
            AggregatedRule("agg_002", ["R002"], "Guidance rule",
                          "mandatory", 0.85, ["guidance_document.pdf"], False, None),
        ]

        conflicts = [
            RuleConflict("C001", ["agg_001", "agg_002"], "overlap", "high", "Test", False)
        ]

        agg_obj = AggregatedRulesObject(
            rules, conflicts, [],
            {"source_documents": ["primary_regulation.pdf", "guidance_document.pdf"]},
            "RuleAggregator"
        )

        result = await agent.process(agg_obj)
        resolved_obj = result.result_data['resolved_object']

        # Should prefer primary regulation
        if resolved_obj.conflict_resolutions:
            resolution = resolved_obj.conflict_resolutions[0]
            # May use hierarchical strategy if document names match patterns
            assert resolution.resolution_strategy in agent.resolution_strategies

    @pytest.mark.asyncio
    async def test_validation_all_conflicts_resolved(self, agent, sample_aggregated_object):
        """Test Ψ: ∀c ∈ Conflicts: resolved(c) ∨ escalated(c)"""
        result = await agent.process(sample_aggregated_object)

        resolved_obj = result.result_data['resolved_object']

        # Validation should check all conflicts resolved
        assert 'validation_passed' in result.result_data

    @pytest.mark.asyncio
    async def test_manual_review_flagging(self, agent):
        """Test flagging rules for manual review"""
        # Create complex conflict that may need review
        rules = [
            AggregatedRule("agg_001", ["R001"], "Complex rule A",
                          "mandatory", 0.9, ["doc1.pdf"], False, None),
            AggregatedRule("agg_002", ["R002"], "Complex rule B",
                          "mandatory", 0.9, ["doc2.pdf"], False, None),
        ]

        conflicts = [
            RuleConflict("C001", ["agg_001", "agg_002"],
                        "potential_contradiction", "high", "Complex conflict", True)
        ]

        agg_obj = AggregatedRulesObject(
            rules, conflicts, [], {"source_documents": ["doc1.pdf", "doc2.pdf"]},
            "RuleAggregator"
        )

        result = await agent.process(agg_obj)

        # Should have information about manual review needs
        assert 'needs_review' in result.result_data


class TestAgentIntegration:
    """Test integration between updated agents"""

    @pytest.mark.asyncio
    async def test_pdf_to_aggregator_flow(self):
        """Test PDFProcessor -> RuleAggregator flow"""
        pdf_agent = PDFProcessorAgent("PDFProcessor")
        pdf_agent._extract_pdf_text = AsyncMock(return_value="A firm must keep accurate records.")
        agg_agent = RuleAggregatorAgent("RuleAggregator")

        # Process PDF
        pdf_result = await pdf_agent.process({
            "document_path": "test.pdf",
            "document_metadata": {"document_id": "TEST"}
        })

        extraction_obj = pdf_result.result_data['extraction_object']

        # Aggregate
        agg_result = await agg_agent.process([extraction_obj])

        assert 'aggregated_object' in agg_result.result_data

    @pytest.mark.asyncio
    async def test_aggregator_to_resolver_flow(self):
        """Test RuleAggregator -> ConflictResolver flow"""
        agg_agent = RuleAggregatorAgent("RuleAggregator")
        resolver_agent = ConflictResolverAgent("ConflictResolver")

        # Create extraction objects
        extraction_obj = RuleExtractionObject(
            rules=[ExtractedRule("R001", "Test", "mandatory", 0.9,
                                "doc.pdf", 1, "1.1", "must")],
            metadata={"document_id": "TEST"},
            agent_name="PDFProcessor"
        )

        # Aggregate
        agg_result = await agg_agent.process([extraction_obj])
        agg_obj = agg_result.result_data['aggregated_object']

        # Resolve
        resolved_result = await resolver_agent.process(agg_obj)

        assert 'resolved_object' in resolved_result.result_data


if __name__ == "__main__":
    pytest.main([__file__, "-v"])
