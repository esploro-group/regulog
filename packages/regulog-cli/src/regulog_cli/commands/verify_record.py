"""``regulog verify-record`` — check a stored proof record against its ``record_sha256``."""

from __future__ import annotations

import json
import stat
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


def _check_record(record_path: Path) -> dict:
    from regulog_core.provenance import RECORD_HASH_FIELD, record_sha256, verify_record

    try:
        record = json.loads(record_path.read_text(encoding="utf-8"))
    except (OSError, ValueError, RecursionError) as exc:
        raise ValueError(f"cannot read record: {exc}") from exc
    if not isinstance(record, dict):
        raise ValueError("a proof record must be a JSON object")

    result = verify_record(record)
    status = {True: "valid", False: "tampered", None: "no_hash"}[result]
    return {
        "status": status,
        "intact": result,
        "proof_id": record.get("proof_id"),
        "stored_record_sha256": record.get(RECORD_HASH_FIELD),
        "computed_record_sha256": record_sha256(record),
    }


def _verify_directory(directory: Path, json_output: bool) -> None:
    try:
        paths = sorted(directory.iterdir(), key=lambda path: path.name)
    except OSError as exc:
        exit_with(EXIT_INVALID_INPUT, f"[red]error[/red]: cannot list records: {exc}")

    records = []
    summary = dict(total=0, valid=0, tampered=0, no_hash=0, invalid=0)
    for path in paths:
        if not path.name.endswith(".json"):
            continue
        try:
            if not stat.S_ISREG(path.stat().st_mode):
                continue
            payload = _check_record(path)
        except (OSError, ValueError, RecursionError) as exc:
            payload = {"status": "invalid", "error": str(exc)}

        status = payload["status"]
        summary[status] += 1
        summary["total"] += 1
        if json_output:
            records.append({"file": path.name, **payload})
        else:
            # Keep one line per record, even for filenames containing newlines.
            name = path.name if path.name.isprintable() else ascii(path.name)
            typer.echo(f"{name}: {status.replace('_', ' ')}")

    if json_output:
        print_json({"records": records, "summary": summary})
    else:
        typer.echo(
            "{total} total: {valid} valid, {tampered} tampered, "
            "{no_hash} no hash, {invalid} invalid".format(**summary)
        )

    if summary["tampered"]:
        raise typer.Exit(EXIT_NON_COMPLIANT)
    if summary["invalid"] or not summary["total"]:
        raise typer.Exit(EXIT_INVALID_INPUT)


def verify_record(
    ctx: typer.Context,
    record_path: Path = typer.Argument(
        ..., exists=True, readable=True, metavar="FILE_OR_DIR",
        help="A proof record or a directory of *.json records (name order, not recursive).",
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

    if record_path.is_dir():
        return _verify_directory(record_path, json_output)

    try:
        payload = _check_record(record_path)
    except ValueError as exc:
        exit_with(EXIT_INVALID_INPUT, f"[red]error[/red]: {exc}")
    status = payload["status"]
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
