"""``regulog verify-record`` — check a stored proof record against its ``record_sha256``."""

from __future__ import annotations

import json
from pathlib import Path

import typer

from regulog_cli.shared import (
    EXIT_INVALID_INPUT,
    EXIT_NON_COMPLIANT,
    JSON_OPTION,
    exit_with,
    print_json,
    print_rich,
)


def verify_record(
    ctx: typer.Context,
    record_path: Path = typer.Argument(
        ..., exists=True, readable=True, dir_okay=False, metavar="FILE",
        help="A proof record JSON written by `regulog verify --persist` or write_proof.",
    ),
    json_flag: bool = JSON_OPTION,
) -> None:
    """Check that a proof record has not been edited since it was written.

    Exit 0 if the record matches its ``record_sha256`` (status ``valid``) or has no
    hash because it was written before regulog added one (status ``no_hash``);
    exit 1 if it does not match (status ``tampered``); exit 2 if the file is not a
    JSON object. This does not re-run the verdict: use ``regulog replay`` for that.
    """
    settings = ctx.obj.get("settings") if ctx.obj else None
    json_output = json_flag or bool(settings and settings.json_output)

    from regulog_core.provenance import RECORD_HASH_FIELD, record_sha256, verify_record

    try:
        record = json.loads(record_path.read_text(encoding="utf-8"))
    except (OSError, UnicodeDecodeError, json.JSONDecodeError) as exc:
        exit_with(EXIT_INVALID_INPUT, f"[red]error[/red]: cannot read record: {exc}")
    if not isinstance(record, dict):
        exit_with(EXIT_INVALID_INPUT, "[red]error[/red]: a proof record must be a JSON object")

    result = verify_record(record)
    status = {True: "valid", False: "tampered", None: "no_hash"}[result]
    payload = {
        "status": status,
        "intact": result,
        "proof_id": record.get("proof_id"),
        "stored_record_sha256": record.get(RECORD_HASH_FIELD),
        "computed_record_sha256": record_sha256(record),
    }

    if json_output:
        print_json(payload)
    elif status == "valid":
        print_rich(f"[green]valid[/green]: {payload['proof_id']} matches its record_sha256")
    elif status == "tampered":
        print_rich(
            f"[red]tampered[/red]: {payload['proof_id']} does not match its record_sha256 "
            f"(stored {payload['stored_record_sha256']}, "
            f"computed {payload['computed_record_sha256']})"
        )
    else:
        print_rich(
            f"[yellow]no hash[/yellow]: {payload['proof_id']} has no record_sha256 "
            "(written before regulog added one); it cannot be checked for edits"
        )

    if status == "tampered":
        raise typer.Exit(EXIT_NON_COMPLIANT)


__all__ = ["verify_record"]
