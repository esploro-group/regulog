"""
Unit tests for PDFProcessorAgent alignment and deterministic extraction behavior.
"""

import asyncio
from unittest.mock import AsyncMock

import pytest
from PyPDF2 import PdfWriter

from regulog_pipeline import DocumentSetMetadata, DocumentSetProcessor, SourceDocument

from regulog_pipeline.agents.pdf_processor import PDFProcessorAgent


class TestPDFProcessorAlignment:
    @pytest.mark.parametrize("filename", ["missing.pdf", "notes.txt", "blank.pdf", "invalid.pdf"])
    def test_unreadable_document_stops_before_rule_extraction(self, tmp_path, filename):
        path = tmp_path / filename
        if filename == "blank.pdf":
            writer = PdfWriter()
            writer.add_blank_page(width=72, height=72)
            with path.open("wb") as stream:
                writer.write(stream)
        elif filename != "missing.pdf":
            path.write_text("A firm must keep records.")

        agent = PDFProcessorAgent("pdf_processor")
        agent._extract_rules_with_llm = AsyncMock()
        with pytest.raises(ValueError) as exc:
            asyncio.run(agent.process_document(str(path), {}))
        assert str(path) in str(exc.value)
        agent._extract_rules_with_llm.assert_not_awaited()

    def test_bad_input_stops_document_set_before_aggregation(self, tmp_path):
        path = tmp_path / "missing.pdf"
        output = tmp_path / "rules.srf.json"
        doc = SourceDocument("id", "Title", "PrimaryRegulation", "FCA", "UK", "1", str(path))
        metadata = DocumentSetMetadata("set", "financial_services", "UK")
        processor = DocumentSetProcessor()
        processor._aggregate_rules_and_detect_conflicts = AsyncMock()

        with pytest.raises(ValueError) as exc:
            asyncio.run(processor.process_document_set([doc], metadata, output))
        assert str(path) in str(exc.value)
        processor._aggregate_rules_and_detect_conflicts.assert_not_awaited()
        assert not output.exists()

    def test_extract_rules_deterministic_assigns_page_and_type(self):
        agent = PDFProcessorAgent("pdf_processor")
        sample = (
            "2.1 A firm must log every execution request. "
            "2.2 A firm must not share raw personal data. "
            "2.3 A firm may share anonymized analytics."
        )

        rules = agent._extract_rules_deterministic(sample, {"document_id": "sample"})

        assert len(rules) >= 3
        assert all(rule.get("page_number") == 1 for rule in rules)
        assert {"obligation", "prohibition", "permission"}.issubset(
            {rule["rule_type"] for rule in rules}
        )

    @pytest.mark.parametrize(
        ("sentence", "expected"),
        [
            ("4.12A.1 R A firm must", "4.12A.1 R"),
            ("COBS 4.12A.13R The risk warning", "4.12A.13R"),
            ("9.2.1 R A firm must", "9.2.1 R"),
            ("COBS 22.2.1R", "22.2.1R"),
            ("PRIN 2A.4.1R", "2A.4.1R"),
            ("4.12A The firm must", "4.12A"),
            ("9.2.1 Risk warnings", "9.2.1"),
            ("2.1 A firm must", "2.1"),
            ("4.12A.1BG A firm should", "4.12A.1BG"),
        ],
    )
    def test_extract_section_reference(self, sentence, expected):
        agent = PDFProcessorAgent("pdf_processor")
        assert agent._extract_section_reference(sentence) == expected
