"""``regulog verify-record`` — check a stored proof record against its ``record_sha256``."""

from __future__ import annotations

import json
import stat
from pathlib import Path
from typing import Any, Optional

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


def _load_chain_records(
    record_path: Path, json_output: bool
) -> tuple[list[Path], list[dict[str, Any]]]:
    if record_path.is_dir():
        try:
            candidates = sorted(record_path.iterdir(), key=lambda path: path.name)
        except OSError as exc:
            exit_with(EXIT_INVALID_INPUT, f"[red]error[/red]: cannot list records: {exc}")
        paths = []
        for path in candidates:
            if not path.name.endswith(".json"):
                continue
            try:
                if not stat.S_ISREG(path.stat().st_mode):
                    continue
            except OSError:
                continue
            paths.append(path)
    else:
        paths = [record_path]
    if not paths:
        exit_with(EXIT_INVALID_INPUT, "[red]error[/red]: no matching proof records")

    files: list[str] = []
    records: list[dict[str, Any]] = []
    errors: list[tuple[int, str, str]] = []
    for index, path in enumerate(paths):
        name = path.name if path.name.isprintable() else ascii(path.name)
        files.append(name)
        try:
            record = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, ValueError, RecursionError) as exc:
            errors.append((index, name, f"cannot read record: {exc}"))
            records.append({})
            continue
        if not isinstance(record, dict):
            errors.append((index, name, "a proof record must be a JSON object"))
            records.append({})
            continue
        records.append(record)
    if errors:
        cli_records = [
            {
                "file": files[index],
                "status": "invalid",
                "reason": "invalid input",
                "error": message,
            }
            for index, _name, message in errors
        ]
        payload = {
            "mode": "chain",
            "status": "invalid",
            "valid": False,
            "intact": None,
            "order_by": None,
            "genesis": None,
            "records": cli_records,
            "summary": {
                "total": len(paths),
                "valid": 0,
                "tampered": 0,
                "no_hash": 0,
                "invalid": len(errors),
            },
            "reason": "invalid input",
            "error": f"{errors[0][1]}: {errors[0][2]}",
            "file": errors[0][1],
            "proof_id": None,
            "index": None,
            "first_bad_record": cli_records[0],
        }
        if json_output:
            print_json(payload)
        else:
            typer.echo(f"invalid: {errors[0][1]}: {errors[0][2]}")
        raise typer.Exit(EXIT_INVALID_INPUT)
    return paths, records


def _verify_chain(
    record_path: Path,
    json_output: bool,
    order_by: Optional[str],
    genesis: Optional[str],
) -> None:
    from regulog_core.provenance import verify_chain

    paths, records = _load_chain_records(record_path, json_output)
    files = [path.name if path.name.isprintable() else ascii(path.name) for path in paths]
    result = verify_chain(records, order_by=order_by, genesis=genesis)

    cli_records: list[dict[str, Any]] = []
    for entry in result["records"]:
        file_name = files[entry["input_index"]]
        cli_record = {"file": file_name}
        cli_record.update(
            {key: value for key, value in entry.items() if key != "input_index"}
        )
        cli_records.append(cli_record)

    bad = result.get("first_bad_record")
    bad_with_file: Optional[dict[str, Any]] = None
    bad_file: Optional[str] = None
    error_message = result.get("error")
    if bad is not None:
        bad_file = files[bad["input_index"]]
        bad_with_file = {"file": bad_file, **bad}
        if error_message is None:
            error_message = f"{bad_file}: {bad.get('reason') or bad.get('error')}"
    if result.get("reason") == "ambiguous order":
        ambiguous = [
            record
            for record in cli_records
            if record.get("reason") == "ambiguous order"
        ]
        names = ", ".join(
            f"{record['file']} ({record.get('proof_id')})" for record in ambiguous
        )
        error_message = f"ambiguous order: {names} share {result['order_by']!r}"

    payload = {
        "mode": "chain",
        "status": result["status"],
        "valid": result["valid"],
        "intact": result["intact"],
        "order_by": result["order_by"],
        "genesis": result["genesis"],
        "records": cli_records,
        "summary": result["summary"],
        "reason": result["reason"],
        "error": error_message,
        "file": bad_file,
        "proof_id": result.get("proof_id"),
        "index": result.get("index"),
        "first_bad_record": bad_with_file,
    }

    if json_output:
        print_json(payload)
    else:
        for entry in cli_records:
            typer.echo(f"{entry['file']}: {entry['status'].replace('_', ' ')}")
        summary = result["summary"]
        typer.echo(
            "{total} total: {valid} valid, {tampered} tampered, "
            "{no_hash} no hash, {invalid} invalid".format(**summary)
        )
        if result["status"] == "tampered":
            typer.echo(f"tampered: {bad_file}: {result['reason']} — {error_message}")
        elif result["status"] == "invalid":
            typer.echo(f"invalid: {bad_file or ''}: {result['reason'] or error_message}")
        else:
            typer.echo(
                f"valid: {summary['total']} chained records ordered by {result['order_by']}"
            )

    if result["status"] == "tampered":
        raise typer.Exit(EXIT_NON_COMPLIANT)
    if result["status"] == "invalid":
        raise typer.Exit(EXIT_INVALID_INPUT)


def verify_record(
    ctx: typer.Context,
    record_path: Path = typer.Argument(
        ..., exists=True, readable=True, metavar="FILE_OR_DIR",
        help="A proof record or a directory of *.json records (name order, not recursive).",
    ),
    json_flag: bool = JSON_OPTION,
    chain: bool = typer.Option(
        False,
        "--chain",
        help=(
            "Check that records ordered by --order-by link through prev_record_sha256 "
            "and end at a genesis hash."
        ),
    ),
    order_by: Optional[str] = typer.Option(
        None,
        "--order-by",
        help="Record field used to order the chain (default: seq if present, else evaluated_at).",
    ),
    genesis: Optional[str] = typer.Option(
        None,
        "--genesis",
        help="Hash expected as the first record's prev_record_sha256 (default: 64 zeros).",
    ),
) -> None:
    """Check that a proof record has not been edited since it was written.

    With ``--chain`` on a directory, also check that the records ordered by
    ``--order-by`` link through ``prev_record_sha256`` and start at 64 zeros or
    ``--genesis``. Exit 0 if valid, exit 1 if any record was edited, reordered or
    missing its link, exit 2 for invalid input. Without ``--chain``, exit 0 if the
    record matches its ``record_sha256`` (status ``valid``) or has no hash because
    it was written before regulog added one (status ``no_hash``); exit 1 if it does
    not match (status ``tampered``); exit 2 if the file is not a JSON object. This
    does not re-run the verdict: use ``regulog replay`` for that.
    """
    settings = ctx.obj.get("settings") if ctx.obj else None
    json_output = json_flag or bool(settings and settings.json_output)

    if chain:
        return _verify_chain(record_path, json_output, order_by, genesis)
    if order_by is not None or genesis is not None:
        exit_with(EXIT_INVALID_INPUT, "[red]error[/red]: --order-by and --genesis require --chain")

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
