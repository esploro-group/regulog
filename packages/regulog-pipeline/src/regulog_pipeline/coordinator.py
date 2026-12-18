"""
Multi-document processing coordinator for regulog

This module coordinates the processing of multiple regulatory documents
into unified rule sets with conflict resolution and provenance tracking.
"""

import asyncio
import hashlib
import json
import logging
from datetime import datetime, timezone
from pathlib import Path
from typing import Dict, List, Optional, Any, Tuple

from regulog_pipeline.agents.pdf_processor import PDFExtractionError, PDFProcessorAgent
from regulog_pipeline.agents.rule_aggregator import RuleAggregatorAgent
from regulog_pipeline.agents.conflict_resolver import ConflictResolverAgent
from regulog_pipeline.agents.quality_evaluator import QualityEvaluatorAgent

try:
    import structlog
    logger = structlog.get_logger(__name__)
except ImportError:
    logger = logging.getLogger(__name__)


class DocumentSetMetadata:
    """Metadata for a set of documents being processed together"""

    def __init__(
        self,
        document_set_id: str,
        vertical: str,
        jurisdiction: str,
        effective_date_range: Optional[Tuple[datetime, datetime]] = None,
        update_frequency: Optional[str] = None
    ):
        self.document_set_id = document_set_id
        self.vertical = vertical
        self.jurisdiction = jurisdiction
        self.effective_date_range = effective_date_range
        self.update_frequency = update_frequency
        self.processing_timestamp = datetime.now(timezone.utc)
        self.regulog_version = "0.1.0"  # TODO: Get from package
        self.processing_parameters: Dict[str, str] = {}

    def to_dict(self) -> Dict[str, Any]:
        return {
            "document_set_id": self.document_set_id,
            "vertical": self.vertical,
            "jurisdiction": self.jurisdiction,
            "effective_date_range": [
                dt.isoformat() if dt else None
                for dt in (self.effective_date_range or (None, None))
            ],
            "update_frequency": self.update_frequency,
            "processing_timestamp": self.processing_timestamp.isoformat(),
            "regulog_version": self.regulog_version,
            "processing_parameters": self.processing_parameters,
        }


class SourceDocument:
    """Represents a source document in the multi-document processing pipeline"""

    def __init__(
        self,
        document_id: str,
        document_title: str,
        document_type: str,
        authority: str,
        jurisdiction: str,
        version: str,
        file_path: str,
        language: str = "en",
        effective_date: Optional[datetime] = None,
        document_hierarchy: Optional[Dict[str, Any]] = None
    ):
        self.document_id = document_id
        self.document_title = document_title
        self.document_type = document_type
        self.authority = authority
        self.jurisdiction = jurisdiction
        self.version = version
        self.file_path = file_path
        self.language = language
        self.effective_date = effective_date
        self.document_hierarchy = document_hierarchy or {}

        # Compute document hash
        self.document_hash = self._compute_document_hash()
        self.processing_timestamp = datetime.now(timezone.utc)

    def _compute_document_hash(self) -> str:
        """Compute SHA-256 hash of document content"""
        try:
            with open(self.file_path, 'rb') as f:
                content = f.read()
                return hashlib.sha256(content).hexdigest()
        except Exception as e:
            logger.warning(f"Could not compute hash for {self.file_path}: {e}")
            return f"error_{datetime.now().timestamp()}"

    def to_dict(self) -> Dict[str, Any]:
        return {
            "document_id": self.document_id,
            "document_title": self.document_title,
            "document_type": self.document_type,
            "authority": self.authority,
            "jurisdiction": self.jurisdiction,
            "version": self.version,
            "file_path": self.file_path,
            "language": self.language,
            "effective_date": self.effective_date.isoformat() if self.effective_date else None,
            "document_hierarchy": self.document_hierarchy,
            "document_hash": self.document_hash,
            "processing_timestamp": self.processing_timestamp.isoformat(),
        }


class DocumentSetProcessingResult:
    """Result of processing a complete document set"""

    def __init__(
        self,
        document_set_metadata: DocumentSetMetadata,
        source_documents: List[SourceDocument],
        total_rules_generated: int,
        conflicts_detected: int,
        conflicts_resolved: int,
        processing_time_ms: int,
        quality_score: float,
        srf_file_path: str
    ):
        self.document_set_metadata = document_set_metadata
        self.source_documents = source_documents
        self.total_rules_generated = total_rules_generated
        self.conflicts_detected = conflicts_detected
        self.conflicts_resolved = conflicts_resolved
        self.processing_time_ms = processing_time_ms
        self.quality_score = quality_score
        self.srf_file_path = srf_file_path

    def to_dict(self) -> Dict[str, Any]:
        return {
            "document_set_metadata": self.document_set_metadata.to_dict(),
            "source_documents": [doc.to_dict() for doc in self.source_documents],
            "total_rules_generated": self.total_rules_generated,
            "conflicts_detected": self.conflicts_detected,
            "conflicts_resolved": self.conflicts_resolved,
            "processing_time_ms": self.processing_time_ms,
            "quality_score": self.quality_score,
            "srf_file_path": self.srf_file_path,
        }


class DocumentSetProcessor:
    """
    Coordinates multi-document processing pipeline

    Example usage for FCA compliance:

    processor = DocumentSetProcessor()

    documents = [
        SourceDocument("fca_cobs_9", "FCA COBS 9 - Suitability", "PrimaryRegulation",
                      "FCA", "UK", "2024.1", "/docs/fca_cobs_9.pdf"),
        SourceDocument("fca_cobs_4", "FCA COBS 4 - Client Communications", "PrimaryRegulation",
                      "FCA", "UK", "2024.1", "/docs/fca_cobs_4.pdf"),
        SourceDocument("fca_fg21_3", "FCA FG21/3 - Suitability Guidance", "GuidanceDocument",
                      "FCA", "UK", "2021.1", "/docs/fca_fg21_3.pdf"),
    ]

    metadata = DocumentSetMetadata("fca_investment_advice_suite", "financial_services", "UK")

    result = await processor.process_document_set(documents, metadata, "/output/fca_rules.srf")
    """

    def __init__(self, max_concurrent_docs: int = 3):
        self.max_concurrent_docs = max_concurrent_docs
        self.pdf_processor = PDFProcessorAgent("pdf_processor")
        self.rule_aggregator = RuleAggregatorAgent("rule_aggregator")
        self.conflict_resolver = ConflictResolverAgent("conflict_resolver")
        self.quality_evaluator = QualityEvaluatorAgent("quality_evaluator")

    async def process_document_set(
        self,
        documents: List[SourceDocument],
        metadata: DocumentSetMetadata,
        output_srf_path: Path
    ) -> DocumentSetProcessingResult:
        """
        Process a complete set of documents into a unified SRF file

        Args:
            documents: List of source documents to process
            metadata: Metadata for the document set
            output_srf_path: Path where the output SRF file should be written

        Returns:
            Processing result with statistics and provenance information
        """
        start_time = datetime.now()
        logger.info(f"Starting document set processing: {len(documents)} documents")

        try:
            # Phase 1: Extract rules from individual documents
            logger.info("Phase 1: Extracting rules from individual documents")
            document_rules = await self._extract_rules_from_documents(documents)

            # Phase 2: Aggregate rules and detect conflicts
            logger.info("Phase 2: Aggregating rules and detecting conflicts")
            aggregated_rules, conflicts = await self._aggregate_rules_and_detect_conflicts(
                document_rules, documents
            )

            # Phase 3: Resolve conflicts
            logger.info("Phase 3: Resolving conflicts")
            resolved_rules, conflict_resolutions = await self._resolve_conflicts(
                aggregated_rules, conflicts, documents
            )

            # Phase 4: Quality evaluation
            logger.info("Phase 4: Quality evaluation")
            quality_score = await self._evaluate_quality(resolved_rules, documents)

            # Phase 5: Generate SRF file
            logger.info("Phase 5: Generating SRF file")
            await self._generate_srf_file(
                resolved_rules, documents, conflict_resolutions,
                metadata, output_srf_path
            )

            # Calculate final statistics
            processing_time = (datetime.now() - start_time).total_seconds() * 1000

            result = DocumentSetProcessingResult(
                document_set_metadata=metadata,
                source_documents=documents,
                total_rules_generated=len(resolved_rules),
                conflicts_detected=len(conflicts),
                conflicts_resolved=len(conflict_resolutions),
                processing_time_ms=max(1, int(processing_time)),
                quality_score=quality_score,
                srf_file_path=str(output_srf_path)
            )

            logger.info(f"Document set processing completed: {len(resolved_rules)} rules generated")
            return result

        except PDFExtractionError:
            # Let callers report invalid input without logging a traceback.
            raise
        except Exception as e:
            logger.error(f"Document set processing failed: {e}", exc_info=True)
            raise

    async def _extract_rules_from_documents(
        self,
        documents: List[SourceDocument]
    ) -> Dict[str, List[Dict[str, Any]]]:
        """Extract rules from each document in parallel"""

        semaphore = asyncio.Semaphore(self.max_concurrent_docs)

        async def process_single_document(doc: SourceDocument) -> Tuple[str, List[Dict[str, Any]]]:
            async with semaphore:
                logger.info(f"Processing document: {doc.document_id}")

                # Use PDF processor agent to extract rules
                extraction_result = await self.pdf_processor.process_document(
                    document_path=doc.file_path,
                    document_metadata=doc.to_dict()
                )

                return doc.document_id, extraction_result.get("rules", [])

        # Process all documents concurrently
        tasks = [process_single_document(doc) for doc in documents]
        results = await asyncio.gather(*tasks)

        return dict(results)

    async def _aggregate_rules_and_detect_conflicts(
        self,
        document_rules: Dict[str, List[Dict[str, Any]]],
        documents: List[SourceDocument]
    ) -> Tuple[List[Dict[str, Any]], List[Dict[str, Any]]]:
        """Aggregate rules from multiple documents and detect conflicts"""

        # Use rule aggregator agent
        aggregation_result = await self.rule_aggregator.aggregate_rules(
            document_rules=document_rules,
            document_metadata=[doc.to_dict() for doc in documents]
        )

        aggregated_rules = aggregation_result.get("aggregated_rules", [])
        conflicts = aggregation_result.get("conflicts", [])

        logger.info(f"Aggregated {len(aggregated_rules)} rules, detected {len(conflicts)} conflicts")

        return aggregated_rules, conflicts

    async def _resolve_conflicts(
        self,
        aggregated_rules: List[Dict[str, Any]],
        conflicts: List[Dict[str, Any]],
        documents: List[SourceDocument]
    ) -> Tuple[List[Dict[str, Any]], List[Dict[str, Any]]]:
        """Resolve conflicts between rules from different documents"""

        if not conflicts:
            return aggregated_rules, []

        # Use conflict resolver agent
        resolution_result = await self.conflict_resolver.resolve_conflicts(
            rules=aggregated_rules,
            conflicts=conflicts,
            document_metadata=[doc.to_dict() for doc in documents]
        )

        resolved_rules = resolution_result.get("resolved_rules", aggregated_rules)
        conflict_resolutions = resolution_result.get("conflict_resolutions", [])

        logger.info(f"Resolved {len(conflict_resolutions)} conflicts")

        return resolved_rules, conflict_resolutions

    async def _evaluate_quality(
        self,
        resolved_rules: List[Dict[str, Any]],
        documents: List[SourceDocument]
    ) -> float:
        """Evaluate the quality of the resolved rule set"""

        # Use quality evaluator agent
        evaluation_result = await self.quality_evaluator.evaluate_rule_set(
            rules=resolved_rules,
            document_metadata=[doc.to_dict() for doc in documents]
        )

        quality_score = evaluation_result.get("quality_score", 0.0)

        logger.info(f"Quality evaluation score: {quality_score:.3f}")

        return quality_score

    async def _generate_srf_file(
        self,
        resolved_rules: List[Dict[str, Any]],
        documents: List[SourceDocument],
        conflict_resolutions: List[Dict[str, Any]],
        metadata: DocumentSetMetadata,
        output_path: Path
    ) -> None:
        """Generate the final SRF file with multi-document support"""

        # TODO: Integrate with Rust SRF writer for multi-document format
        logger.info(f"Generating SRF file: {output_path}")

        # For now, create a JSON representation
        srf_data = {
            "metadata": metadata.to_dict(),
            "source_documents": [doc.to_dict() for doc in documents],
            "rules": resolved_rules,
            "conflict_resolutions": conflict_resolutions,
            "format_version": "multi_document_v1"
        }

        # Ensure output directory exists
        output_path.parent.mkdir(parents=True, exist_ok=True)

        # Write JSON for now (will be replaced with binary SRF format)
        json_path = output_path.with_suffix('.json')
        with open(json_path, 'w') as f:
            json.dump(srf_data, f, indent=2, default=str)

        logger.info(f"SRF data written to {json_path} (JSON format - will be binary in final version)")
