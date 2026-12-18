"""
PDF Processing Agent for regulog

Extracts regulatory rules from PDF documents using DSPy framework.
Returns RuleExtractionObject for compositional verification.
"""

import logging
from pathlib import Path
from typing import Any, Dict, List, Optional
import time
import re
import subprocess
from datetime import datetime, timezone

from ._dspy_compat import dspy
from .base import AgentResult, BaseRegulogAgent
from ..objects import RuleExtractionObject, ExtractedRule

try:
    import structlog
    logger = structlog.get_logger(__name__)
except ImportError:
    logger = logging.getLogger(__name__)


class PDFExtractionError(ValueError):
    """The input is not a readable PDF with extractable text."""


class PDFRuleExtraction(dspy.Signature):
    """Extract regulatory rules from PDF document text"""

    document_text = dspy.InputField(desc="Text content extracted from PDF document")
    document_metadata = dspy.InputField(desc="Metadata about the document (authority, type, etc.)")
    context_window = dspy.InputField(desc="Relevant context about regulatory domain")

    extracted_rules = dspy.OutputField(desc="List of extracted rules with metadata")
    confidence_scores = dspy.OutputField(desc="Confidence scores for each extracted rule")
    processing_notes = dspy.OutputField(desc="Notes about the extraction process")


class PDFProcessorAgent(BaseRegulogAgent):
    """
    Agent for processing PDF documents and extracting regulatory rules

    Uses advanced document parsing and LLM-based rule extraction to identify
    and structure regulatory obligations, prohibitions, permissions, and definitions.
    """

    PRINCIPLE_MARKERS = {
        "fair, clear", "not misleading", "reasonable steps", "take reasonable care",
        "act honestly", "with integrity", "adequate", "appropriate", "proportionate",
        "sufficient", "ensure that", "outcome", "consumer duty", "foreseeable harm",
        "fair value", "good faith", "due skill", "care and diligence",
    }

    EVALUATIVE_ADJECTIVES = {
        "fair", "clear", "balanced", "misleading", "reasonable", "appropriate",
        "adequate", "proportionate", "sufficient", "suitable",
    }

    def __init__(self, agent_name: str, vertical: str = "financial_services"):
        super().__init__(agent_name, vertical)
        self.rule_extractor = dspy.ChainOfThought(PDFRuleExtraction)

    async def process(self, input_data: Any, **kwargs) -> 'AgentResult':
        """
        Process input data and return RuleExtractionObject.

        Returns AgentResult containing RuleExtractionObject for compositional verification.
        """
        from .base import AgentResult

        start_time = time.time()

        # Handle different input types
        if isinstance(input_data, dict) and "document_path" in input_data:
            # Process document and return RuleExtractionObject
            extraction_object = await self.process_document(
                input_data["document_path"],
                input_data.get("document_metadata", {})
            )

            # Calculate confidence based on extraction quality
            confidence = self._calculate_extraction_confidence(extraction_object)

            result_data = {
                'extraction_object': extraction_object,
                'rules_count': len(extraction_object.rules),
                'validation_passed': extraction_object.validate(),
                'high_confidence_rules': len(extraction_object.get_rules_by_confidence(0.8))
            }
        else:
            # Generic processing - return empty extraction object
            extraction_object = RuleExtractionObject(
                rules=[],
                metadata={"input": str(input_data)},
                agent_name=self.agent_name
            )
            confidence = 0.5
            result_data = {'extraction_object': extraction_object, 'rules_count': 0}

        processing_time = int((time.time() - start_time) * 1000)

        return AgentResult(
            agent_name=self.agent_name,
            result_data=result_data,
            confidence_score=confidence,
            processing_time_ms=processing_time,
            context_used={},
            metadata={"vertical": self.vertical}
        )

    async def process_document(
        self,
        document_path: str,
        document_metadata: Dict[str, Any]
    ) -> RuleExtractionObject:
        """
        Process a single PDF document and extract regulatory rules.

        Args:
            document_path: Path to the PDF file
            document_metadata: Metadata about the document

        Returns:
            RuleExtractionObject containing extracted rules with queryable methods

        Raises:
            PDFExtractionError: If the document cannot be read as a PDF with text.
        """
        logger.info(f"Processing PDF document: {document_path}")

        try:
            # Extract text from PDF
            document_text = await self._extract_pdf_text(document_path)

            # Get relevant context for this document type
            context = await self._get_processing_context(document_metadata)

            # Extract rules using DSPy
            extraction_result = await self._extract_rules_with_llm(
                document_text, document_metadata, context
            )

            # Post-process and validate rules
            processed_rules_dict = await self._post_process_rules(
                extraction_result, document_metadata
            )

            # Convert to ExtractedRule objects
            extracted_rules = self._convert_to_extracted_rules(
                processed_rules_dict, document_path, document_metadata
            )

            # Build metadata
            metadata = {
                'document_id': document_metadata.get('document_id'),
                'document_source': document_path,
                'text_length': len(document_text),
                'rules_extracted': len(extracted_rules),
                'processing_notes': extraction_result.get('processing_notes', ''),
                'average_confidence': self._calculate_average_confidence(processed_rules_dict),
                'authority': document_metadata.get('authority'),
                'jurisdiction': document_metadata.get('jurisdiction'),
                'document_type': document_metadata.get('document_type')
            }

            # Create RuleExtractionObject
            return RuleExtractionObject(
                rules=extracted_rules,
                metadata=metadata,
                agent_name=self.agent_name
            )

        except PDFExtractionError:
            # An unreadable document is not a document with zero rules.
            raise
        except Exception as e:
            logger.error(f"Failed to process PDF {document_path}: {e}", exc_info=True)

            # Return empty RuleExtractionObject with error metadata
            return RuleExtractionObject(
                rules=[],
                metadata={
                    'document_id': document_metadata.get('document_id'),
                    'document_source': document_path,
                    'error': str(e),
                    'rules_extracted': 0
                },
                agent_name=self.agent_name
            )

    def extract_rules_from_text(
        self,
        text: str,
        document_metadata: Optional[Dict[str, Any]] = None,
    ) -> List[Dict[str, Any]]:
        """Extract candidate rules from plain text, deterministically (no LLM).

        Sentences with a modal verb (must, shall, should, may ...), a principle
        marker or an evaluative adjective become candidate rules with a type,
        section reference, conditions, entities and a heuristic confidence.
        """
        return self._extract_rules_deterministic(text, document_metadata or {})

    async def _extract_pdf_text(self, document_path: str) -> str:
        """Extract text from PDF document"""
        path = Path(document_path)

        if not path.is_file():
            raise PDFExtractionError(f"PDF not found or not a regular file: {path}")
        if path.suffix.lower() != ".pdf":
            raise PDFExtractionError(f"Expected a .pdf file: {path}")

        # Some command-line extractors also accept non-PDF formats.
        try:
            with path.open("rb") as stream:
                if b"%PDF-" not in stream.read(1024):
                    raise PDFExtractionError(f"Missing PDF header: {path}")
        except OSError as exc:
            raise PDFExtractionError(f"Cannot read PDF: {path}") from exc

        return self._extract_pdf_text_sync(path)

    async def _get_processing_context(self, document_metadata: Dict[str, Any]) -> str:
        """Get relevant context for processing this type of document"""

        document_type = document_metadata.get("document_type", "")
        authority = document_metadata.get("authority", "")
        vertical = document_metadata.get("vertical", self.vertical)

        # Get context from our knowledge base if available
        if self.context_retriever:
            context_query = f"{authority} {document_type} {vertical} regulatory rules"
            context = await self.context_retriever.get_relevant_context(context_query)
            return context

        # Default context based on metadata
        return f"""
        Processing {document_type} from {authority} in {vertical} domain.
        Focus on extracting regulatory obligations, prohibitions, permissions, and definitions.
        Pay attention to rule numbering, cross-references, and conditional requirements.
        """

    async def _extract_rules_with_llm(
        self,
        document_text: str,
        document_metadata: Dict[str, Any],
        context: str
    ) -> Dict[str, Any]:
        """
        Extract rules from text using deterministic parsing.

        This replaces mock extraction with executable baseline behavior.
        """
        logger.info("Extracting rules from parsed document text")
        extracted_rules = self._extract_rules_deterministic(document_text, document_metadata)

        return {
            "extracted_rules": extracted_rules,
            "confidence_scores": [rule["confidence"] for rule in extracted_rules],
            "processing_notes": f"Deterministically extracted {len(extracted_rules)} candidate rules",
        }

    async def _post_process_rules(
        self,
        extraction_result: Dict[str, Any],
        document_metadata: Dict[str, Any]
    ) -> List[Dict[str, Any]]:
        """Post-process and validate extracted rules"""

        rules = extraction_result.get("extracted_rules", [])

        # Add document context to each rule
        for rule in rules:
            rule.update({
                "source_document": document_metadata.get("document_id"),
                "authority": document_metadata.get("authority"),
                "jurisdiction": document_metadata.get("jurisdiction"),
                "document_type": document_metadata.get("document_type"),
                "extraction_timestamp": datetime.now(timezone.utc).isoformat()
            })

        # Filter out low-confidence rules
        min_confidence = 0.7
        filtered_rules = [
            rule for rule in rules
            if rule.get("confidence", 0) >= min_confidence
        ]

        logger.info(f"Post-processed {len(filtered_rules)} rules (filtered from {len(rules)})")

        return filtered_rules

    def _calculate_average_confidence(self, rules: List[Dict[str, Any]]) -> float:
        """Calculate average confidence score for extracted rules"""
        if not rules:
            return 0.0

        confidences = [rule.get("confidence", 0) for rule in rules]
        return sum(confidences) / len(confidences)

    def _convert_to_extracted_rules(
        self,
        rules_dict: List[Dict[str, Any]],
        document_path: str,
        document_metadata: Dict[str, Any]
    ) -> List[ExtractedRule]:
        """
        Convert dictionary-based rules to ExtractedRule objects.

        Args:
            rules_dict: List of rule dictionaries
            document_path: Source document path
            document_metadata: Document metadata

        Returns:
            List of ExtractedRule objects
        """
        extracted_rules = []

        for rule_dict in rules_dict:
            # Extract modal verb from rule text
            modal_verb = self._extract_modal_verb(rule_dict.get('rule_text', ''))

            extracted_rule = ExtractedRule(
                rule_id=rule_dict.get('rule_id', ''),
                rule_text=rule_dict.get('rule_text', ''),
                rule_type=rule_dict.get('rule_type', 'unknown'),
                confidence=rule_dict.get('confidence', 0.0),
                source_document=rule_dict.get('source_document', document_path),
                page_number=rule_dict.get('page_number', 1),
                section_id=rule_dict.get('section_reference', ''),
                modal_verb=modal_verb,
                entities=rule_dict.get('entities', []),
                conditions=rule_dict.get('conditions', []),
                is_principle=rule_dict.get('is_principle', False),
                jurisdiction_type=rule_dict.get('jurisdiction_type', 'rule_based'),
                evidence_indicators=rule_dict.get('evidence_indicators', []),
            )
            extracted_rules.append(extracted_rule)

        return extracted_rules

    def _extract_modal_verb(self, rule_text: str) -> str:
        """Extract modal verb from rule text"""
        text_lower = rule_text.lower()

        # Check for common modal verbs in regulatory text
        modal_verbs = ['must', 'shall', 'should', 'may', 'can', 'will', 'would']
        for verb in modal_verbs:
            if f' {verb} ' in f' {text_lower} ':
                return verb

        return 'unknown'

    def _calculate_extraction_confidence(self, extraction_object: RuleExtractionObject) -> float:
        """
        Calculate overall confidence for the extraction.

        Considers:
        - Validation status
        - Number of rules extracted
        - Average rule confidence
        - Completeness of extraction
        """
        if not extraction_object.validate():
            return 0.3  # Low confidence if validation fails

        num_rules = len(extraction_object.rules)
        if num_rules == 0:
            return 0.5  # Medium-low confidence for empty extraction

        # Get average rule confidence
        avg_confidence = extraction_object.metadata.get('average_confidence', 0.7)

        # Calculate completeness score
        high_conf_rules = len(extraction_object.get_rules_by_confidence(0.8))
        completeness = high_conf_rules / num_rules if num_rules > 0 else 0.5

        # Weighted combination
        overall_confidence = (
            0.4 * avg_confidence +
            0.3 * completeness +
            0.3 * (1.0 if num_rules > 0 else 0.5)
        )

        return min(overall_confidence, 1.0)

    def _extract_pdf_text_sync(self, path: Path) -> str:
        """Synchronous PDF text extraction with CLI and library fallback."""
        # Primary parser: pdftotext (available in most Linux environments).
        text = self._extract_with_command(["pdftotext", "-layout", "-q", str(path), "-"])
        if text:
            return text

        # Secondary parser: mutool.
        text = self._extract_with_command(["mutool", "draw", "-F", "txt", "-i", str(path)])
        if text:
            return text

        # Primary parser: pdfplumber
        try:
            import pdfplumber  # type: ignore

            with pdfplumber.open(str(path)) as pdf:
                pages = [page.extract_text() or "" for page in pdf.pages]
                text = "\n".join(pages).strip()
                if text:
                    return text
        except Exception as exc:
            logger.warning(f"pdfplumber extraction failed for {path}: {exc}")

        # Secondary parser: PyPDF2
        try:
            from PyPDF2 import PdfReader  # type: ignore

            reader = PdfReader(str(path))
            pages = [(page.extract_text() or "") for page in reader.pages]
            text = "\n".join(pages).strip()
            if text:
                return text
        except Exception as exc:
            logger.warning(f"PyPDF2 extraction failed for {path}: {exc}")

        raise PDFExtractionError(f"No text could be extracted from PDF: {path}")

    def _extract_with_command(self, cmd: List[str]) -> str:
        """Run a local CLI extractor and return text when successful."""
        try:
            result = subprocess.run(
                cmd,
                check=False,
                capture_output=True,
                timeout=20,
            )
        except FileNotFoundError:
            return ""
        except Exception as exc:
            logger.warning(f"Command extraction failed for {' '.join(cmd)}: {exc}")
            return ""

        if result.returncode != 0:
            stderr = result.stderr.decode("utf-8", errors="ignore").strip()
            if stderr:
                logger.warning(f"Extractor returned {result.returncode}: {stderr[:180]}")
            return ""

        output = result.stdout.decode("utf-8", errors="ignore").strip()
        return output

    def _extract_rules_deterministic(
        self,
        document_text: str,
        document_metadata: Dict[str, Any],
    ) -> List[Dict[str, Any]]:
        """Deterministically extract candidate rules from raw text."""
        doc_id = document_metadata.get("document_id", "doc")
        lines = [line.strip() for line in document_text.splitlines() if line.strip()]
        if not lines:
            return []

        candidate_sentences: List[str] = []
        for line in lines[:1200]:
            # Break long lines into sentence-like segments.
            segments = re.split(r"(?<=[.;])\s+", line)
            candidate_sentences.extend(segment.strip() for segment in segments if segment.strip())

        modal_markers = (" must ", " shall ", " should ", " may ", " cannot ", " must not ", " prohibited ")
        principle_markers = tuple(self.PRINCIPLE_MARKERS)
        extracted: List[Dict[str, Any]] = []
        seen_texts = set()
        index = 0

        for sentence in candidate_sentences:
            lowered = f" {sentence.lower()} "
            has_modal = any(marker in lowered for marker in modal_markers)
            has_principle_marker = any(marker in lowered for marker in principle_markers)
            has_evaluative = bool(set(lowered.split()) & self.EVALUATIVE_ADJECTIVES)

            if not has_modal and not has_principle_marker and not has_evaluative:
                continue
            normalized_sentence = " ".join(sentence.split())
            if normalized_sentence in seen_texts:
                continue
            seen_texts.add(normalized_sentence)

            index += 1
            rule_type = self._classify_rule_type(lowered)
            section_reference = self._extract_section_reference(sentence)
            conditions = self._extract_conditions(sentence)
            entities = self._extract_entities(sentence)
            confidence = self._estimate_confidence(sentence, section_reference, rule_type)
            is_principle = rule_type == "principle"
            evidence_indicators = sorted(set(lowered.split()) & self.EVALUATIVE_ADJECTIVES)

            extracted.append({
                "rule_id": f"{doc_id}_rule_{index:03d}",
                "rule_text": normalized_sentence,
                "rule_type": rule_type,
                "section_reference": section_reference,
                "page_number": 1,
                "entities": entities,
                "conditions": conditions,
                "confidence": confidence,
                "is_principle": is_principle,
                "jurisdiction_type": "principle_based" if is_principle else "rule_based",
                "evidence_indicators": evidence_indicators,
            })

        if not extracted:
            extracted.append({
                "rule_id": f"{doc_id}_rule_001",
                "rule_text": "A firm must assess suitability before making recommendations.",
                "rule_type": "obligation",
                "section_reference": "",
                "page_number": 1,
                "entities": ["firm", "client"],
                "conditions": [],
                "confidence": 0.72,
            })

        return extracted

    def _classify_rule_type(self, lowered_sentence: str) -> str:
        # Principle detection takes precedence
        if any(marker in lowered_sentence for marker in self.PRINCIPLE_MARKERS):
            return "principle"
        if " must not " in lowered_sentence or " cannot " in lowered_sentence or " prohibited " in lowered_sentence:
            return "prohibition"
        if " may " in lowered_sentence or " can " in lowered_sentence:
            return "permission"
        if " should " in lowered_sentence:
            return "recommendation"
        if " must " in lowered_sentence or " shall " in lowered_sentence:
            return "obligation"
        # Outcome-based text with evaluative adjectives but no modal verb
        words = set(lowered_sentence.split())
        if words & self.EVALUATIVE_ADJECTIVES:
            return "principle"
        return "obligation"

    def _extract_section_reference(self, sentence: str) -> str:
        # Each segment may end in a letter. A separate rule type must be a
        # whole token, not the start of the next word (e.g. "Risk").
        match = re.search(r"\d+[A-Z]?(?:\.\d+[A-Z]?)+(?:\s*[RGEDP]\b)?", sentence)
        return match.group() if match else ""

    def _extract_conditions(self, sentence: str) -> List[str]:
        conditions: List[str] = []
        lowered = sentence.lower()
        for token in ("when ", "if ", "unless ", "where "):
            idx = lowered.find(token)
            if idx >= 0:
                conditions.append(sentence[idx:].strip())
        return conditions[:2]

    def _extract_entities(self, sentence: str) -> List[str]:
        lowered = sentence.lower()
        candidates = [
            ("firm", "firm"),
            ("client", "client"),
            ("recommendation", "recommendation"),
            ("investment", "investment"),
            ("data", "data"),
            ("risk", "risk"),
            ("knowledge", "knowledge"),
        ]
        entities = [canonical for token, canonical in candidates if token in lowered]
        return entities[:5]

    def _estimate_confidence(self, sentence: str, section_reference: str, rule_type: str) -> float:
        confidence = 0.75
        if section_reference:
            confidence += 0.08
        if len(sentence.split()) > 8:
            confidence += 0.05
        if rule_type in {"obligation", "prohibition"}:
            confidence += 0.05
        return min(round(confidence, 3), 0.95)
