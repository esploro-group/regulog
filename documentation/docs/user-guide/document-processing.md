# Document Processing

How regulog processes regulatory PDFs into executable rule sets.

---

## Overview

Document processing transforms regulatory PDFs into structured rule sets that can be used for compliance verification.

```mermaid
graph LR
    A[PDF Documents] --> B[Text Extraction]
    B --> C[Rule Identification]
    C --> D[Structure Parsing]
    D --> E[Confidence Scoring]
    E --> F[SRF Output]
```

---

## Processing Pipeline

### Stage 1: PDF Extraction

`regulog process` requires a `.pdf` file with extractable text. If the file is
missing, invalid or has no readable text, the command names the file and exits
with code 2 without writing an SRF. For an image-only scan, run OCR first.

In Python, `PDFProcessorAgent.process_document` raises `PDFExtractionError`
(a `ValueError`) in these cases. `DocumentSetProcessor` stops the whole set
before aggregation rather than substituting sample rules or skipping the file.

Extract text and structure from PDF documents:

```python
from regulog import RegulogEngine

engine = RegulogEngine()
result = await engine.process_document(
    pdf_path="regulations/fca_cobs_9.pdf",
    vertical="financial_services"
)
```

The extractor preserves:
- Page numbers
- Section headings
- Paragraph structure
- Tables and lists

### Stage 2: Rule Identification

In deterministic extraction, `section_reference` records the first matching
section number in the sentence. For example, `COBS 4.12A.13R` gives `4.12A.13R`
and `4.12A.1 R A firm must` gives `4.12A.1 R`. This is a text match, not a
check that the provision exists.

The PDFProcessorAgent identifies regulatory rules using LLM-based analysis:

```python
from regulog_pipeline.agents import PDFProcessorAgent

agent = PDFProcessorAgent(vertical="financial_services")
extraction_obj = await agent.process(pdf_path)

# Access extracted rules
for rule in extraction_obj.rules:
    print(f"{rule.rule_id}: {rule.rule_text[:100]}...")
    print(f"  Type: {rule.rule_type}, Confidence: {rule.confidence}")
```

### Stage 3: Rule Structure

Each extracted rule contains:

| Field | Description |
|-------|-------------|
| `rule_id` | Unique identifier |
| `rule_text` | Full text of the rule |
| `rule_type` | mandatory, recommendation, or prohibition |
| `confidence` | Extraction confidence (0.0-1.0) |
| `source_document` | Original PDF path |
| `page_number` | Page where rule appears |
| `section_id` | Section identifier |
| `modal_verb` | must, should, may, etc. |
| `entities` | Extracted entities |
| `conditions` | Rule conditions |
| `dependencies` | Related rules |

---

## Multi-Document Processing

Process multiple documents together with conflict detection:

```python
from regulog_pipeline import DocumentSetProcessor, SourceDocument, DocumentSetMetadata

# Define documents
documents = [
    SourceDocument(
        document_id="fca_cobs_9",
        document_title="FCA COBS Chapter 9",
        document_type="PrimaryRegulation",
        authority="FCA",
        jurisdiction="UK",
        file_path="./regulations/fca_cobs_9.pdf"
    ),
    SourceDocument(
        document_id="fca_cobs_10",
        document_title="FCA COBS Chapter 10",
        document_type="PrimaryRegulation",
        authority="FCA",
        jurisdiction="UK",
        file_path="./regulations/fca_cobs_10.pdf"
    ),
]

# Define metadata
metadata = DocumentSetMetadata(
    document_set_id="fca_suitability_2024",
    vertical="financial_services",
    jurisdiction="UK"
)

# Process
processor = DocumentSetProcessor()
result = await processor.process_document_set(
    documents=documents,
    metadata=metadata,
    output_path="./rules/fca_suitability.srf"
)

print(f"Total rules: {result.total_rules_generated}")
print(f"Conflicts detected: {result.conflicts_detected}")
print(f"Conflicts resolved: {result.conflicts_resolved}")
```

---

## Rule Aggregation

When processing multiple documents, rules are aggregated:

```python
from regulog_pipeline.agents import RuleAggregatorAgent

aggregator = RuleAggregatorAgent(vertical="financial_services")
aggregated = await aggregator.process([extraction1, extraction2, extraction3])

# Check for conflicts
conflicts = aggregated.get_conflicts()
for conflict in conflicts:
    print(f"Conflict: {conflict.conflict_type}")
    print(f"  Rules: {conflict.conflicting_rule_ids}")
    print(f"  Requires review: {conflict.requires_manual_review}")
```

### Conflict Types

| Type | Description |
|------|-------------|
| `direct_contradiction` | Rules directly contradict each other |
| `threshold_mismatch` | Different thresholds for same requirement |
| `scope_overlap` | Overlapping applicability with different outcomes |
| `temporal_conflict` | Different effective dates create ambiguity |

---

## Conflict Resolution

The ConflictResolverAgent resolves detected conflicts:

```python
from regulog_pipeline.agents import ConflictResolverAgent

resolver = ConflictResolverAgent(vertical="financial_services")
resolved = await resolver.process(aggregated)

# Check resolutions
for resolution in resolved.conflict_resolutions:
    print(f"Conflict: {resolution.conflict_id}")
    print(f"  Chosen: {resolution.chosen_rule_id}")
    print(f"  Discarded: {resolution.discarded_rule_ids}")
    print(f"  Rationale: {resolution.resolution_rationale}")
```

### Resolution Strategies

| Strategy | When Used |
|----------|-----------|
| `hierarchy` | Primary regulation takes precedence over guidance |
| `recency` | More recent regulation takes precedence |
| `specificity` | More specific rule takes precedence |
| `manual_review` | Conflict flagged for human review |

---

## Output Format: SRF

Processed rules are stored in regulog Regulatory Format (SRF):

```python
# SRF file structure
{
    "metadata": {
        "document_set_id": "fca_suitability_2024",
        "created_at": "2024-01-15T10:30:00Z",
        "regulog_version": "0.1.0",
        "vertical": "financial_services"
    },
    "rules": [...],
    "datalog_program": "...",
    "predicate_signatures": [...],
    "vector_index": "base64_encoded_index"
}
```

### Loading SRF Files

```python
from regulog import RegulogEngine

engine = RegulogEngine()
await engine.initialize()
await engine.load_rule_set("./rules/fca_suitability.srf")

# Now ready for verification
result = await engine.verify_compliance(entity_data, rule_set_path)
```

---

## Quality Scoring

Each processing result includes quality metrics:

```python
result = await engine.process_document(pdf_path)

print(f"Quality score: {result.quality_score:.0%}")
print(f"Quality passed: {result.quality_passed}")

# Quality thresholds from config
config = RegulogConfig(
    min_precision_at_5=0.80,
    min_recall_at_10=0.70,
    min_overall_quality=0.75
)
```

---

## Best Practices

### 1. Document Preparation

- Use high-quality PDF scans
- Ensure text is selectable (not image-only)
- Include complete document (don't skip sections)

### 2. Vertical Configuration

Match the vertical to your domain:

```python
# Financial services
engine.process_document(pdf, vertical="financial_services")

# General regulatory
engine.process_document(pdf, vertical="general")
```

### 3. Quality Verification

Always check quality scores:

```python
result = await engine.process_document(pdf)
if not result.quality_passed:
    logger.warning(f"Low quality extraction: {result.quality_score}")
    # Consider re-processing or manual review
```

---

## Next Steps

- [Compliance Verification](compliance-verification.md) - Using processed rules
- [Document Processor API](../components/document-processor.md) - Full API reference
