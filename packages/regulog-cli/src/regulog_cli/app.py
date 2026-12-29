"""Top-level Typer application + ``main()`` console-script entry point.

Every subcommand is wired here. Global flags (``--config``, ``--log-level``,
``--log-format``, ``--quiet``, ``--verbose``, ``--json``) are parsed in the
top-level callback and stashed on ``ctx.obj`` so each command can read the
resolved settings in a single line.
"""

from __future__ import annotations

from pathlib import Path
from typing import Optional

import typer

from regulog_cli.commands import (
    demo as demo_cmd,
    doctor as doctor_cmd,
    guide as guide_cmd,
    init as init_cmd,
    process as process_cmd,
    quality as quality_cmd,
    regimes as regimes_cmd,
    replay as replay_cmd,
    rules as rules_cmd,
    scenarios as scenarios_cmd,
    verify as verify_cmd,
    verify_record as verify_record_cmd,
    ui as ui_cmd,
    version as version_cmd,
)
from regulog_cli.commands import index as index_cmd
from regulog_cli.commands import mcp as mcp_cmd
from regulog_cli.config import RegulogSettings, load_settings
from regulog_cli.shared import configure_logging


app = typer.Typer(
    name="regulog",
    help=(
        "regulog: compliance checks inside finance AI agents. A proposed action is "
        "checked against Datalog rules and released, blocked or escalated, with the rule "
        "that fired, a derivation and a replayable proof record.\n\n"
        "Start with `regulog demo` (offline, no API keys). Coding agents: `regulog guide`."
    ),
    invoke_without_command=True,
    add_completion=False,
    rich_markup_mode="rich",
)


OVERVIEW = """[bold]regulog[/] · compliance checks inside finance AI agents

A proposed action (a promotion, a recommendation, an order) is checked against
Datalog rules before it happens: [green]released[/], [red]blocked[/] with the rule that fired,
or [yellow]escalated[/] when regulog cannot vouch for it. Every verdict comes with a
derivation, an audit trail and a replayable proof record.

[bold]Try it[/] (offline, no API keys):
  [bold #b79b52]$[/] regulog demo          a tour: block, release, replay, gate an agent, fail closed
  [bold #b79b52]$[/] regulog ui            the same in your browser on 127.0.0.1
  [bold #b79b52]$[/] regulog samples       sample rule packs and ready-made scenarios
  [bold #b79b52]$[/] regulog verify --example promotion-blocked

[bold]For coding agents[/]: [bold #b79b52]regulog guide[/] (or [bold]regulog guide --json[/]) prints the
commands, the verdict JSON shape and the exit codes.

All commands: [bold]regulog --help[/]. Sample rules are illustrative paraphrases,
not legal advice."""


@app.callback()
def _root(
    ctx: typer.Context,
    config: Optional[Path] = typer.Option(
        None,
        "--config",
        help="Path to a TOML config file overriding ./regulog.toml + ~/.regulog/config.toml.",
    ),
    log_level: Optional[str] = typer.Option(
        None,
        "--log-level",
        help="Log level: DEBUG | INFO | WARNING | ERROR.",
    ),
    log_format: Optional[str] = typer.Option(
        None,
        "--log-format",
        help="Log format: text | json.",
    ),
    quiet: bool = typer.Option(False, "--quiet", "-q", help="Lower log level to WARNING."),
    verbose: bool = typer.Option(False, "--verbose", help="Raise log level to DEBUG."),
    json_output: bool = typer.Option(
        False,
        "--json",
        help="Emit JSON output on every subcommand that supports it.",
    ),
) -> None:
    """Resolve layered settings + configure logging once for every subcommand."""
    settings = load_settings(config)

    # CLI flag overrides (highest precedence).
    overrides: dict[str, object] = {}
    if log_level is not None:
        overrides["log_level"] = log_level.upper()
    if log_format is not None:
        overrides["log_format"] = log_format.lower()
    if quiet and not verbose:
        overrides["log_level"] = "WARNING"
    if verbose and not quiet:
        overrides["log_level"] = "DEBUG"
    if json_output:
        overrides["json_output"] = True

    settings = settings.with_overrides(**overrides)
    configure_logging(level=settings.log_level, format=settings.log_format)

    ctx.ensure_object(dict)
    ctx.obj["settings"] = settings

    if ctx.invoked_subcommand is None:
        from regulog_cli.shared import print_rich

        print_rich(OVERVIEW)
        raise typer.Exit(0)


# ---------------------------------------------------------------------------
# Direct subcommands
# ---------------------------------------------------------------------------

app.command("demo", help="Offline tour, no API keys: block, release, replay, a gated agent.")(
    demo_cmd.demo
)
app.command("guide", help="Concise usage for coding agents: commands, verdict JSON, exit codes.")(
    guide_cmd.guide
)
app.command("verify", help="Check a request against rules; exit 0 released, 1 not released.")(
    verify_cmd.verify
)
app.command("samples", help="List the bundled sample rule packs and scenarios.")(
    ui_cmd.samples_cmd
)
app.command("ui", help="Start the local web UI on 127.0.0.1 and open the browser.")(ui_cmd.ui)
app.command("process", help="Process a regulatory PDF into a regulog rule set.")(
    process_cmd.process
)
app.command("quality", help="Score a regulog rule set against quality metrics.")(
    quality_cmd.quality
)
app.command("index", help="Build a zvec semantic index from a regulation corpus.")(
    index_cmd.index
)
app.command("replay", help="Re-run a stored proof and report whether it reproduces.")(
    replay_cmd.replay
)
app.command(
    "verify-record",
    help="Check a stored proof record against its record_sha256; exit 1 if it was edited.",
)(verify_record_cmd.verify_record)
app.command("mcp", help="Serve regulog's tools to coding agents over MCP (stdio).")(
    mcp_cmd.mcp
)
app.command("init", help="Scaffold a new regulog compliance project.")(init_cmd.init)
app.command("doctor", help="Health-check installed regulog components.")(doctor_cmd.doctor)
app.command("version", help="Print regulog-cli + workspace member versions.")(
    version_cmd.version
)


# ---------------------------------------------------------------------------
# Subcommand groups
# ---------------------------------------------------------------------------

app.add_typer(rules_cmd.app, name="rules", help="Manage rule packs (pack/sign/verify/show/list).")
app.add_typer(
    scenarios_cmd.app,
    name="scenarios",
    help="List + run installed scenario suites.",
)
app.add_typer(
    regimes_cmd.app,
    name="regimes",
    help="Inspect regulatory regimes derived from installed rule packs.",
)


def main() -> None:
    """Console-script entry point.

    Wraps Typer's invocation so that ``SystemExit`` codes propagate cleanly
    out of the wheel-installed ``regulog`` binary.
    """
    app()


# Exposed so tests can import the configured settings type without circulars.
__all__ = ["app", "main", "RegulogSettings"]
