"""``regulog process`` — process a regulatory PDF into rules.

Capability-gated on ``regulog-pipeline``. The command lazy-imports
:class:`regulog_pipeline.coordinator.DocumentSetProcessor` so an install of
the core CLI without the pipeline extra still loads cleanly; invoking
``regulog process`` without the dependency exits 3 with an install hint.
"""

from __future__ import annotations

import asyncio
import hashlib
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, Optional

import typer
from rich.markup import escape

from regulog_cli.shared import (
    EXIT_INVALID_INPUT,
    exit_with,
    print_json,
    print_rich,
    require,
)


def process(
    ctx: typer.Context,
    pdf_path: Path = typer.Argument(..., exists=True, readable=True),
    vertical: str = typer.Option("financial_services", "--vertical"),
    output: Optional[Path] = typer.Option(
        None,
        "--output",
        help="Output path for the SRF artifact (default: <pdf>.srf alongside the input).",
    ),
    json_flag: bool = typer.Option(False, "--json", help="Emit JSON instead of a summary."),
) -> None:
    """Run the multi-document pipeline against a single PDF."""
    settings = ctx.obj.get("settings") if ctx.obj else None
    json_output = json_flag or bool(settings and settings.json_output)

    if not pdf_path.is_file():
        exit_with(EXIT_INVALID_INPUT, f"[red]error[/red]: not a file: {pdf_path}")

    pipeline = require("regulog_pipeline")
    from regulog_pipeline.agents.pdf_processor import PDFExtractionError

    coordinator = pipeline.coordinator

    output_path = output or pdf_path.with_suffix(".srf.json")
    metadata = coordinator.DocumentSetMetadata(
        document_set_id=hashlib.sha256(str(pdf_path).encode()).hexdigest()[:12],
        vertical=vertical,
        jurisdiction="UNKNOWN",
    )
    document = coordinator.SourceDocument(
        document_id=pdf_path.stem,
        document_title=pdf_path.name,
        document_type="PrimaryRegulation",
        authority="UNKNOWN",
        jurisdiction="UNKNOWN",
        version=datetime.now(timezone.utc).strftime("%Y.%m.%d"),
        file_path=str(pdf_path),
    )

    processor = coordinator.DocumentSetProcessor()

    async def _run() -> Any:
        return await processor.process_document_set(
            documents=[document],
            metadata=metadata,
            output_srf_path=output_path,
        )

    try:
        result = asyncio.run(_run())
    except PDFExtractionError as exc:
        exit_with(EXIT_INVALID_INPUT, f"[red]error[/red]: {escape(str(exc))}")

    payload: Dict[str, Any] = result.to_dict() if hasattr(result, "to_dict") else dict(result)

    if json_output:
        print_json(payload)
    else:
        from rich.table import Table

        table = Table(title="regulog process", show_header=True, header_style="bold")
        table.add_column("field")
        table.add_column("value")
        table.add_row("output", str(output_path))
        table.add_row("rules_generated", str(payload.get("total_rules_generated", 0)))
        table.add_row("conflicts_detected", str(payload.get("conflicts_detected", 0)))
        table.add_row("conflicts_resolved", str(payload.get("conflicts_resolved", 0)))
        table.add_row("processing_time_ms", str(payload.get("processing_time_ms", 0)))
        table.add_row("quality_score", f"{payload.get('quality_score', 0.0):.3f}")
        print_rich(table)


__all__ = ["process"]
