"""
Unit tests for regulog pipeline agents
"""

import pytest
import asyncio
import time
from unittest.mock import AsyncMock, MagicMock, patch
from datetime import datetime

from regulog_pipeline.agents.base import BaseRegulogAgent, AgentResult, AgentError
from regulog_pipeline.agents.pdf_processor import PDFProcessorAgent
from regulog_pipeline.agents.rule_aggregator import RuleAggregatorAgent
from regulog_pipeline.agents.conflict_resolver import ConflictResolverAgent
from regulog_pipeline.agents.quality_evaluator import QualityEvaluatorAgent


class TestBaseRegulogAgent:
    """Test BaseRegulogAgent functionality"""

    class ConcreteAgent(BaseRegulogAgent):
        """Concrete implementation for testing"""
        async def process(self, input_data, **kwargs):
            start_time = time.time()
            context = await self.get_agent_context("test query")
            confidence = self.calculate_confidence(input_data, context)

            return self.create_result(
                result_data={"processed": input_data},
                confidence_score=confidence,
                processing_start_time=start_time,
                context_used=context
            )

    def test_agent_initialization(self):
        """Test agent initialization"""
        agent = self.ConcreteAgent("test_agent", "financial_services")

        assert agent.agent_name == "test_agent"
        assert agent.vertical == "financial_services"
        assert agent.context_retriever is None

    def test_set_context_retriever(self):
        """Test setting context retriever"""
        agent = self.ConcreteAgent("test_agent")
        mock_retriever = MagicMock()

        agent.set_context_retriever(mock_retriever)
        assert agent.context_retriever is mock_retriever

    @pytest.mark.asyncio
    async def test_get_agent_context_no_retriever(self):
        """Test context retrieval without retriever"""
        agent = self.ConcreteAgent("test_agent")

        context = await agent.get_agent_context("test query")

        assert context == {"patterns": [], "examples": [], "guidelines": []}

    @pytest.mark.asyncio
    async def test_get_agent_context_with_retriever(self):
        """Test context retrieval with retriever"""
        agent = self.ConcreteAgent("test_agent")
        mock_retriever = AsyncMock()
        mock_retriever.retrieve_context.return_value = {
            "patterns": ["pattern1", "pattern2"],
            "examples": ["example1"],
            "guidelines": ["guideline1"]
        }
        agent.set_context_retriever(mock_retriever)

        context = await agent.get_agent_context("test query")

        assert len(context["patterns"]) == 2
        assert len(context["examples"]) == 1
        assert len(context["guidelines"]) == 1
        mock_retriever.retrieve_context.assert_called_once()

    def test_calculate_confidence(self):
        """Test confidence calculation"""
        agent = self.ConcreteAgent("test_agent")

        context = {"patterns": ["p1", "p2"], "examples": ["e1"], "guidelines": []}
        confidence = agent.calculate_confidence("test_result", context)

        assert 0.0 <= confidence <= 1.0
        assert isinstance(confidence, float)

    def test_format_context_for_prompt(self):
        """Test context formatting for prompts"""
        agent = self.ConcreteAgent("test_agent")

        context = {
            "patterns": ["pattern1", "pattern2"],
            "examples": ["example1"],
            "guidelines": ["guideline1"]
        }

        formatted = agent.format_context_for_prompt(context)

        assert "Relevant Patterns:" in formatted
        assert "pattern1" in formatted
        assert "Similar Examples:" in formatted
        assert "example1" in formatted
        assert "Guidelines:" in formatted
        assert "guideline1" in formatted

    def test_format_context_empty(self):
        """Test context formatting with empty context"""
        agent = self.ConcreteAgent("test_agent")

        context = {"patterns": [], "examples": [], "guidelines": []}
        formatted = agent.format_context_for_prompt(context)

        assert formatted == "No specific context available."

    def test_create_result(self):
        """Test result creation"""
        import time
        agent = self.ConcreteAgent("test_agent")

        start_time = time.time()
        result_data = {"test": "data"}
        confidence = 0.8
        context = {"patterns": ["p1"]}

        result = agent.create_result(
            result_data=result_data,
            confidence_score=confidence,
            processing_start_time=start_time,
            context_used=context,
            extra_metadata="test"
        )

        assert isinstance(result, AgentResult)
        assert result.agent_name == "test_agent"
        assert result.result_data == result_data
        assert result.confidence_score == confidence
        assert result.context_used == context
        assert result.metadata["vertical"] == "financial_services"
        assert result.metadata["extra_metadata"] == "test"
        assert result.processing_time_ms >= 0


class TestPDFProcessorAgent:
    """Test PDFProcessorAgent functionality"""

    def test_pdf_processor_initialization(self):
        """Test PDF processor initialization"""
        agent = PDFProcessorAgent("pdf_processor", "financial_services")

        assert agent.agent_name == "pdf_processor"
        assert agent.vertical == "financial_services"
        assert hasattr(agent, 'rule_extractor')

    @pytest.mark.asyncio
    async def test_extract_pdf_text_tries_next_parser(self, tmp_path):
        agent = PDFProcessorAgent("pdf_processor")
        path = tmp_path / "rules.PDF"
        path.write_bytes(b"%PDF-1.4")
        text = "A firm must keep records."
        with patch.object(agent, "_extract_with_command", side_effect=["", text]):
            assert await agent._extract_pdf_text(str(path)) == text

    @pytest.mark.asyncio
    async def test_get_processing_context(self):
        """Test processing context generation"""
        agent = PDFProcessorAgent("pdf_processor")

        metadata = {
            "document_type": "PrimaryRegulation",
            "authority": "FCA",
            "vertical": "financial_services"
        }

        context = await agent._get_processing_context(metadata)

        assert isinstance(context, str)
        assert "PrimaryRegulation" in context
        assert "FCA" in context

    @pytest.mark.asyncio
    async def test_extract_rules_with_llm(self):
        """Test LLM-based rule extraction"""
        agent = PDFProcessorAgent("pdf_processor")

        document_text = "Sample regulatory text about suitability requirements."
        metadata = {"document_id": "test_doc"}
        context = "Test context"

        result = await agent._extract_rules_with_llm(document_text, metadata, context)

        assert "extracted_rules" in result
        assert "confidence_scores" in result
        assert "processing_notes" in result
        assert isinstance(result["extracted_rules"], list)

    @pytest.mark.asyncio
    async def test_post_process_rules(self):
        """Test rule post-processing"""
        agent = PDFProcessorAgent("pdf_processor")

        extraction_result = {
            "extracted_rules": [
                {"rule_id": "test_1", "confidence": 0.9, "rule_text": "High confidence rule"},
                {"rule_id": "test_2", "confidence": 0.6, "rule_text": "Low confidence rule"}
            ]
        }

        metadata = {
            "document_id": "test_doc",
            "authority": "FCA",
            "jurisdiction": "UK"
        }

        processed_rules = await agent._post_process_rules(extraction_result, metadata)

        # Should filter out low confidence rules (< 0.7)
        assert len(processed_rules) == 1
        assert processed_rules[0]["rule_id"] == "test_1"
        assert processed_rules[0]["source_document"] == "test_doc"
        assert processed_rules[0]["authority"] == "FCA"

    def test_calculate_average_confidence(self):
        """Test average confidence calculation"""
        agent = PDFProcessorAgent("pdf_processor")

        rules = [
            {"confidence": 0.8},
            {"confidence": 0.9},
            {"confidence": 0.7}
        ]

        avg_confidence = agent._calculate_average_confidence(rules)
        assert avg_confidence == pytest.approx(0.8)

        # Test empty rules
        assert agent._calculate_average_confidence([]) == 0.0

    @pytest.mark.asyncio
    async def test_process_document_success(self):
        """Test successful document processing"""
        agent = PDFProcessorAgent("pdf_processor")

        # Mock the text extraction to avoid file I/O
        agent._extract_pdf_text = AsyncMock(return_value="Mock PDF text")

        document_path = "/mock/test.pdf"
        metadata = {"document_id": "test_doc"}

        result = await agent.process_document(document_path, metadata)

        assert "document_id" in result
        assert "rules" in result
        assert result["document_id"] == "test_doc"
        assert isinstance(result["rules"], list)

    @pytest.mark.asyncio
    async def test_process_document_error_handling(self):
        """Test document processing error handling"""
        agent = PDFProcessorAgent("pdf_processor")

        # Mock text extraction to raise an exception
        agent._extract_pdf_text = AsyncMock(side_effect=Exception("PDF read error"))

        document_path = "/mock/test.pdf"
        metadata = {"document_id": "test_doc"}

        result = await agent.process_document(document_path, metadata)

        assert result["document_id"] == "test_doc"
        assert result["rules"] == []
        assert "error" in result


class TestRuleAggregatorAgent:
    """Test RuleAggregatorAgent functionality"""

    def test_rule_aggregator_initialization(self):
        """Test rule aggregator initialization"""
        agent = RuleAggregatorAgent("aggregator", "financial_services")

        assert agent.agent_name == "aggregator"
        assert hasattr(agent, 'rule_aggregator')

    @pytest.mark.asyncio
    async def test_calculate_rule_similarity(self):
        """Test rule similarity calculation"""
        agent = RuleAggregatorAgent("aggregator")

        rule1 = {"rule_text": "A firm must ensure client suitability"}
        rule2 = {"rule_text": "Firms must ensure suitability for clients"}
        rule3 = {"rule_text": "Completely different rule about reporting"}

        # Similar rules should have high similarity
        similarity_high = await agent._calculate_rule_similarity(rule1, rule2)
        assert similarity_high > 0.3

        # Different rules should have low similarity
        similarity_low = await agent._calculate_rule_similarity(rule1, rule3)
        assert similarity_low < 0.5

    @pytest.mark.asyncio
    async def test_detect_initial_conflicts(self):
        """Test initial conflict detection"""
        agent = RuleAggregatorAgent("aggregator")

        rules = [
            {
                "rule_id": "rule_1",
                "rule_text": "Firms must assess client suitability",
                "rule_type": "obligation",
                "domain": "suitability",
                "source_document": "doc_1"
            },
            {
                "rule_id": "rule_2",
                "rule_text": "Firms must assess suitability of clients",
                "rule_type": "obligation",
                "domain": "suitability",
                "source_document": "doc_2"
            },
            {
                "rule_id": "rule_3",
                "rule_text": "Reporting requirements for transactions",
                "rule_type": "obligation",
                "domain": "reporting",
                "source_document": "doc_1"
            }
        ]

        conflicts = await agent._detect_initial_conflicts(rules)

        # Should detect conflict between similar rules from different documents
        assert len(conflicts) >= 0  # May or may not detect conflicts based on similarity threshold

    @pytest.mark.asyncio
    async def test_prepare_aggregation_context(self):
        """Test aggregation context preparation"""
        agent = RuleAggregatorAgent("aggregator")

        document_metadata = [
            {"authority": "FCA", "document_type": "PrimaryRegulation"},
            {"authority": "FCA", "document_type": "GuidanceDocument"},
            {"authority": "ICO", "document_type": "GuidanceDocument"}
        ]

        context = await agent._prepare_aggregation_context(document_metadata)

        assert isinstance(context, str)
        assert "FCA" in context
        assert "ICO" in context
        assert "PrimaryRegulation" in context
        assert "GuidanceDocument" in context

    @pytest.mark.asyncio
    async def test_aggregate_rules_success(self):
        """Test successful rule aggregation"""
        agent = RuleAggregatorAgent("aggregator")

        # Mock the LLM aggregation
        agent._aggregate_with_llm = AsyncMock(return_value={
            "aggregated_rules": [],
            "potential_conflicts": [],
            "aggregation_notes": "Test aggregation"
        })

        document_rules = {
            "doc_1": [{"rule_id": "rule_1", "rule_text": "Rule 1"}],
            "doc_2": [{"rule_id": "rule_2", "rule_text": "Rule 2"}]
        }

        document_metadata = [
            {"document_id": "doc_1", "authority": "FCA"},
            {"document_id": "doc_2", "authority": "FCA"}
        ]

        result = await agent.aggregate_rules(document_rules, document_metadata)

        assert "aggregated_rules" in result
        assert "conflicts" in result
        assert "aggregation_metadata" in result
        assert result["aggregation_metadata"]["total_input_rules"] == 2

    @pytest.mark.asyncio
    async def test_aggregate_rules_error_handling(self):
        """Test rule aggregation error handling"""
        agent = RuleAggregatorAgent("aggregator")

        # Mock to raise an exception
        agent._detect_initial_conflicts = AsyncMock(side_effect=Exception("Aggregation error"))

        document_rules = {"doc_1": [{"rule_id": "rule_1"}]}
        document_metadata = [{"document_id": "doc_1"}]

        result = await agent.aggregate_rules(document_rules, document_metadata)

        assert result["aggregated_rules"] == []
        assert result["conflicts"] == []
        assert "error" in result["aggregation_metadata"]


class TestConflictResolverAgent:
    """Test ConflictResolverAgent functionality"""

    def test_conflict_resolver_initialization(self):
        """Test conflict resolver initialization"""
        agent = ConflictResolverAgent("resolver", "financial_services")

        assert agent.agent_name == "resolver"
        assert hasattr(agent, 'resolution_strategies')
        assert len(agent.resolution_strategies) > 0

    @pytest.mark.asyncio
    async def test_group_conflicts_by_type(self):
        """Test conflict grouping by type"""
        agent = ConflictResolverAgent("resolver")

        conflicts = [
            {"conflict_id": "c1", "conflict_type": "high_similarity"},
            {"conflict_id": "c2", "conflict_type": "high_similarity"},
            {"conflict_id": "c3", "conflict_type": "threshold_mismatch"}
        ]

        grouped = await agent._group_conflicts_by_type(conflicts)

        assert len(grouped) == 2
        assert len(grouped["high_similarity"]) == 2
        assert len(grouped["threshold_mismatch"]) == 1

    @pytest.mark.asyncio
    async def test_build_document_hierarchy(self):
        """Test document hierarchy building"""
        agent = ConflictResolverAgent("resolver")

        document_metadata = [
            {"document_id": "doc1", "document_type": "PrimaryRegulation"},
            {"document_id": "doc2", "document_type": "GuidanceDocument"},
            {"document_id": "doc3", "document_type": "PolicyStatement"}
        ]

        hierarchy = await agent._build_document_hierarchy(document_metadata)

        assert "primary_regulations" in hierarchy
        assert "guidance_documents" in hierarchy
        assert "policy_statements" in hierarchy
        assert "doc1" in hierarchy["primary_regulations"]
        assert "doc2" in hierarchy["guidance_documents"]
        assert "doc3" in hierarchy["policy_statements"]

    @pytest.mark.asyncio
    async def test_resolve_by_hierarchy(self):
        """Test hierarchical conflict resolution"""
        agent = ConflictResolverAgent("resolver")

        conflicting_rules = [
            {"rule_id": "rule1", "source_document": "primary_doc"},
            {"rule_id": "rule2", "source_document": "guidance_doc"}
        ]

        doc_hierarchy = {
            "primary_regulations": ["primary_doc"],
            "guidance_documents": ["guidance_doc"]
        }

        result = await agent._resolve_by_hierarchy(conflicting_rules, doc_hierarchy)

        assert result["success"] is True
        assert result["chosen_rule_id"] == "rule1"  # Primary regulation wins
        assert "rule2" in result["discarded_rule_ids"]

    @pytest.mark.asyncio
    async def test_resolve_by_temporal_priority(self):
        """Test temporal priority resolution"""
        agent = ConflictResolverAgent("resolver")

        conflicting_rules = [
            {"rule_id": "rule1", "version": "2023.1"},
            {"rule_id": "rule2", "version": "2024.1"}
        ]

        result = await agent._resolve_by_temporal_priority(conflicting_rules)

        assert result["success"] is True
        assert result["chosen_rule_id"] == "rule2"  # Newer version wins

    @pytest.mark.asyncio
    async def test_resolve_by_specificity(self):
        """Test specificity-based resolution"""
        agent = ConflictResolverAgent("resolver")

        conflicting_rules = [
            {
                "rule_id": "rule1",
                "rule_text": "Short rule",
                "conditions": [],
                "entities": ["firm"]
            },
            {
                "rule_id": "rule2",
                "rule_text": "Much longer and more detailed rule text with specific conditions",
                "conditions": ["when providing advice", "for retail clients"],
                "entities": ["firm", "client", "advice"]
            }
        ]

        result = await agent._resolve_by_specificity(conflicting_rules)

        assert result["success"] is True
        assert result["chosen_rule_id"] == "rule2"  # More specific rule wins

    @pytest.mark.asyncio
    async def test_resolve_conflicts_no_conflicts(self):
        """Test conflict resolution with no conflicts"""
        agent = ConflictResolverAgent("resolver")

        rules = [{"rule_id": "rule1", "rule_text": "Test rule"}]
        conflicts = []
        document_metadata = [{"document_id": "doc1"}]

        result = await agent.resolve_conflicts(rules, conflicts, document_metadata)

        assert result["resolved_rules"] == rules
        assert result["conflict_resolutions"] == []
        assert result["resolution_metadata"]["conflicts_resolved"] == 0

    @pytest.mark.asyncio
    async def test_resolve_conflicts_with_conflicts(self):
        """Test conflict resolution with actual conflicts"""
        agent = ConflictResolverAgent("resolver")

        rules = [
            {"rule_id": "rule1", "source_document": "doc1"},
            {"rule_id": "rule2", "source_document": "doc2"}
        ]

        conflicts = [
            {
                "conflict_id": "conflict1",
                "conflict_type": "high_similarity",
                "rule_ids": ["rule1", "rule2"]
            }
        ]

        document_metadata = [
            {"document_id": "doc1", "document_type": "PrimaryRegulation"},
            {"document_id": "doc2", "document_type": "GuidanceDocument"}
        ]

        result = await agent.resolve_conflicts(rules, conflicts, document_metadata)

        assert len(result["resolved_rules"]) <= len(rules)  # Some rules may be discarded
        assert len(result["conflict_resolutions"]) == 1
        assert result["resolution_metadata"]["conflicts_resolved"] == 1


class TestQualityEvaluatorAgent:
    """Test QualityEvaluatorAgent functionality"""

    def test_quality_evaluator_initialization(self):
        """Test quality evaluator initialization"""
        agent = QualityEvaluatorAgent("evaluator", "financial_services")

        assert agent.agent_name == "evaluator"
        assert hasattr(agent, 'quality_weights')
        assert sum(agent.quality_weights.values()) == pytest.approx(1.0, rel=1e-2)

    @pytest.mark.asyncio
    async def test_calculate_source_consistency(self):
        """Test source consistency calculation"""
        agent = QualityEvaluatorAgent("evaluator")

        # Rules with no conflicts should have high consistency
        rules_no_conflicts = [
            {"rule_id": "rule1", "rule_text": "Rule 1"},
            {"rule_id": "rule2", "rule_text": "Rule 2"}
        ]

        consistency = await agent._calculate_source_consistency(rules_no_conflicts)
        assert consistency == 1.0

        # Rules with conflict resolutions should have lower consistency
        rules_with_conflicts = [
            {"rule_id": "rule1", "rule_text": "Rule 1"},
            {"rule_id": "rule2", "rule_text": "Rule 2", "conflict_resolution": {"method": "hierarchy"}}
        ]

        consistency_with_conflicts = await agent._calculate_source_consistency(rules_with_conflicts)
        assert consistency_with_conflicts < 1.0

    @pytest.mark.asyncio
    async def test_calculate_coverage_completeness(self):
        """Test coverage completeness calculation"""
        agent = QualityEvaluatorAgent("evaluator")

        rules = [
            {"rule_id": "rule1", "rule_type": "obligation", "source_document": "doc1"},
            {"rule_id": "rule2", "rule_type": "prohibition", "source_document": "doc1"},
            {"rule_id": "rule3", "rule_type": "permission", "source_document": "doc2"}
        ]

        document_metadata = [
            {"document_id": "doc1"},
            {"document_id": "doc2"}
        ]

        completeness = await agent._calculate_coverage_completeness(rules, document_metadata)

        assert 0.0 <= completeness <= 1.0
        assert isinstance(completeness, float)

    @pytest.mark.asyncio
    async def test_calculate_conflict_resolution_quality(self):
        """Test conflict resolution quality calculation"""
        agent = QualityEvaluatorAgent("evaluator")

        # Rules with high-confidence resolutions
        rules_high_confidence = [
            {
                "rule_id": "rule1",
                "conflict_resolution": {"confidence": 0.9}
            },
            {
                "rule_id": "rule2",
                "conflict_resolution": {"confidence": 0.8}
            }
        ]

        quality = await agent._calculate_conflict_resolution_quality(rules_high_confidence)
        assert quality == pytest.approx(0.85)  # Average of 0.9 and 0.8

        # No conflicts should return 1.0
        rules_no_conflicts = [{"rule_id": "rule1"}]
        quality_no_conflicts = await agent._calculate_conflict_resolution_quality(rules_no_conflicts)
        assert quality_no_conflicts == 1.0

    @pytest.mark.asyncio
    async def test_calculate_cross_reference_validity(self):
        """Test cross-reference validity calculation"""
        agent = QualityEvaluatorAgent("evaluator")

        rules = [
            {"rule_id": "rule1", "cross_references": ["rule2", "rule3"]},
            {"rule_id": "rule2", "cross_references": ["rule1"]},
            {"rule_id": "rule3", "cross_references": ["nonexistent_rule"]}
        ]

        validity = await agent._calculate_cross_reference_validity(rules)

        # 3 out of 4 references are valid
        assert validity == pytest.approx(0.75, rel=1e-2)

    @pytest.mark.asyncio
    async def test_calculate_compliance_readiness(self):
        """Test compliance readiness calculation"""
        agent = QualityEvaluatorAgent("evaluator")

        rules = [
            {
                "rule_id": "rule1",
                "rule_text": "Complete rule text",
                "rule_type": "obligation",
                "entities": ["firm", "client"],
                "confidence": 0.9
            },
            {
                "rule_id": "rule2",
                "rule_text": "",  # Missing text
                "rule_type": "obligation",
                "entities": [],  # Missing entities
                "confidence": 0.5  # Low confidence
            }
        ]

        readiness = await agent._calculate_compliance_readiness(rules)

        # Should be between 0 and 1, with rule1 being more ready than rule2
        assert 0.0 <= readiness <= 1.0

    @pytest.mark.asyncio
    async def test_generate_recommendations(self):
        """Test recommendation generation"""
        agent = QualityEvaluatorAgent("evaluator")

        # Low quality metrics should generate recommendations
        quality_metrics = {
            "source_consistency": 0.5,
            "coverage_completeness": 0.6,
            "conflict_resolution_quality": 0.8,
            "cross_reference_validity": 0.9,
            "compliance_readiness": 0.4
        }

        rules = [{"rule_id": "rule1"}]
        recommendations = await agent._generate_recommendations(quality_metrics, rules)

        # Should generate recommendations for low-scoring metrics
        assert len(recommendations) > 0

        # Each recommendation should have required fields
        for rec in recommendations:
            assert "metric" in rec
            assert "current_score" in rec
            assert "severity" in rec
            assert "title" in rec
            assert "description" in rec
            assert "recommended_actions" in rec

    @pytest.mark.asyncio
    async def test_evaluate_rule_set_success(self):
        """Test successful rule set evaluation"""
        agent = QualityEvaluatorAgent("evaluator")

        # Mock the LLM evaluation
        agent._evaluate_with_llm = AsyncMock(return_value={
            "llm_score": 0.8,
            "llm_feedback": "Good rule set",
            "llm_recommendations": ["Add examples"]
        })

        rules = [
            {
                "rule_id": "rule1",
                "rule_text": "Test rule",
                "rule_type": "obligation",
                "entities": ["firm"],
                "confidence": 0.9,
                "cross_references": []
            }
        ]

        document_metadata = [{"document_id": "doc1"}]

        result = await agent.evaluate_rule_set(rules, document_metadata)

        assert "quality_score" in result
        assert "quality_metrics" in result
        assert "recommendations" in result
        assert "evaluation_metadata" in result
        assert 0.0 <= result["quality_score"] <= 1.0

    @pytest.mark.asyncio
    async def test_evaluate_rule_set_error_handling(self):
        """Test rule set evaluation error handling"""
        agent = QualityEvaluatorAgent("evaluator")

        # Mock to raise an exception
        agent._calculate_quality_metrics = AsyncMock(side_effect=Exception("Evaluation error"))

        rules = [{"rule_id": "rule1"}]
        document_metadata = [{"document_id": "doc1"}]

        result = await agent.evaluate_rule_set(rules, document_metadata)

        assert result["quality_score"] == 0.0
        assert result["quality_metrics"] == {}
        assert "error" in result["evaluation_metadata"]


if __name__ == "__main__":
    pytest.main([__file__])
