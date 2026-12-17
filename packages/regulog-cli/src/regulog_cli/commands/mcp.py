"""``regulog mcp``: serve regulog's tools over MCP on stdio (see ``regulog_cli.mcp_server``)."""

from __future__ import annotations

import os
from pathlib import Path
from typing import Optional

import typer

from regulog_cli.shared import EXIT_CAPABILITY_MISSING, exit_with

INSTALL_HINT = (
    "the MCP server needs the `mcp` package (Python 3.10+). Install it with: "
    "uv tool install --force \"regulog-cli[mcp,carveout] @ "
    "git+https://github.com/esploro-group/regulog#subdirectory=packages/regulog-cli\", "
    "or in a checkout: uv sync --all-packages --all-extras"
)


def mcp(
    root: Optional[Path] = typer.Option(
        None, "--root",
        help="Directory that relative paths (rules files, proof records) resolve against. "
             "Default: the current directory.",
    ),
) -> None:
    """Serve regulog's tools to coding agents (Claude Code, Codex, Cursor) over MCP on stdio."""
    try:
        import mcp as _mcp  # noqa: F401
    except ImportError:
        exit_with(EXIT_CAPABILITY_MISSING, f"[red]error[/red]: {INSTALL_HINT}")
    if root is not None:
        os.chdir(root)
    from regulog_cli.mcp_server import serve

    serve()


__all__ = ["mcp", "INSTALL_HINT"]
