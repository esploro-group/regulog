"""``regulog --help`` exits 0 and lists every subcommand."""

from __future__ import annotations

from typer.testing import CliRunner

from regulog_cli.app import app


_EXPECTED = (
    "verify",
    "process",
    "quality",
    "index",
    "rules",
    "replay",
    "verify-record",
    "scenarios",
    "regimes",
    "init",
    "doctor",
    "version",
    "demo",
    "guide",
    "samples",
    "ui",
)


def test_app_help_exits_zero(runner: CliRunner) -> None:
    result = runner.invoke(app, ["--help"])
    assert result.exit_code == 0


def test_app_help_lists_every_subcommand(runner: CliRunner) -> None:
    result = runner.invoke(app, ["--help"])
    assert result.exit_code == 0
    out = result.stdout
    for command in _EXPECTED:
        assert command in out, f"missing {command!r} in --help output"


def test_app_no_args_shows_help(runner: CliRunner) -> None:
    result = runner.invoke(app, [])
    # no_args_is_help=True returns exit code 2 with the help screen.
    assert "verify" in result.stdout or "verify" in (result.stderr or "")


def test_rules_subgroup_help(runner: CliRunner) -> None:
    result = runner.invoke(app, ["rules", "--help"])
    assert result.exit_code == 0
    for sub in ("pack", "sign", "verify", "show", "list"):
        assert sub in result.stdout


def test_scenarios_subgroup_help(runner: CliRunner) -> None:
    result = runner.invoke(app, ["scenarios", "--help"])
    assert result.exit_code == 0
    assert "list" in result.stdout
    assert "run" in result.stdout


def test_regimes_subgroup_help(runner: CliRunner) -> None:
    result = runner.invoke(app, ["regimes", "--help"])
    assert result.exit_code == 0
    assert "list" in result.stdout
    assert "info" in result.stdout
