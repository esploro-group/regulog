"""Regenerate the README images in documentation/docs/assets/readme/.

    uv run python scripts/readme_assets.py            # both images
    uv run python scripts/readme_assets.py demo       # only regulog-demo.svg
    uv run python scripts/readme_assets.py session    # only session-claude-code.svg

* ``regulog-demo.svg``: a real run of ``regulog demo``, rendered with rich.
* ``session-claude-code.svg``: the real Claude Code session in
  ``session-claude-code.json`` (prompt, the regulog tool calls and the answer, taken
  verbatim from ``claude -p --output-format stream-json`` with the plugin loaded), drawn
  as a chat card. Lines are only dropped, never edited; a dropped run shows as "…".
  To record a new session, run the prompt in that file with the plugin installed and
  replace the JSON (see documentation/docs/integrations/agent-harnesses.md).

The banners (banner-light.svg, banner-dark.svg) are hand-written SVG.
"""

from __future__ import annotations

import json
import os
import re
import subprocess
import sys
from html import escape
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
OUT = ROOT / "documentation" / "docs" / "assets" / "readme"

INK, INK_900, GOLD, GOLD_600, PAPER = "#14324f", "#0d2338", "#b79b52", "#9c8340", "#fbfaf7"
MUTED, RULE = "#5b6b7a", "#e4dfd2"
SANS = "-apple-system, 'Segoe UI', Helvetica, Arial, sans-serif"
MONO = "ui-monospace, SFMono-Regular, Menlo, Consolas, monospace"
SERIF = "Georgia, 'Times New Roman', serif"


# ---------------------------------------------------------------------------
# regulog demo -> SVG
# ---------------------------------------------------------------------------


def demo_svg() -> Path:
    from rich.console import Console
    from rich.terminal_theme import TerminalTheme
    from rich.text import Text

    env = {**os.environ, "FORCE_COLOR": "1", "COLUMNS": "100", "TERM": "xterm-256color"}
    env.pop("NO_COLOR", None)
    proc = subprocess.run(["uv", "run", "--no-sync", "regulog", "demo"], cwd=ROOT, env=env,
                          capture_output=True, text=True, check=True)
    text = proc.stdout  # shown exactly as printed
    # A light theme in the brand colours: readable on GitHub's light and dark pages.
    theme = TerminalTheme(
        background=(0xfb, 0xfa, 0xf7), foreground=(0x14, 0x32, 0x4f),
        normal=[(0x0d, 0x23, 0x38), (0xb0, 0x2a, 0x1e), (0x2e, 0x6b, 0x34), (0x9c, 0x83, 0x40),
                (0x14, 0x32, 0x4f), (0x7a, 0x3e, 0x8a), (0x1f, 0x6f, 0x7a), (0x6b, 0x72, 0x80)],
        bright=[(0x5b, 0x6b, 0x7a), (0xc6, 0x3b, 0x2d), (0x37, 0x80, 0x3e), (0x9c, 0x83, 0x40),
                (0x1d, 0x4b, 0x75), (0x8e, 0x4f, 0x9e), (0x26, 0x83, 0x8f), (0x14, 0x32, 0x4f)],
    )
    console = Console(record=True, width=100, force_terminal=True, color_system="truecolor",
                      file=open(os.devnull, "w"))
    console.print(Text.from_ansi(text))
    path = OUT / "regulog-demo.svg"
    console.save_svg(str(path), title="uv run regulog demo   (a real run, offline, no API keys)",
                     theme=theme)
    return path


# ---------------------------------------------------------------------------
# Claude Code session -> chat card SVG
# ---------------------------------------------------------------------------

# Which lines of the answer to show (0-based, inclusive ranges). Lines are only
# dropped, never edited; each gap is drawn as "…".
SESSION_KEEP = [(0, 8), (-4, -1)]
WIDTH, PAD, BODY_PX, LINE_H = 920, 28, 14, 21
WRAP = 104  # characters per body line


def _spans(md: str):
    """Split a markdown line into (text, style) runs: bold, code, italic or plain."""
    out = []
    for part in re.split(r"(\*\*[^*]+\*\*|`[^`]+`|\*[^*]+\*)", md):
        if not part:
            continue
        if part.startswith("**"):
            inner = part[2:-2]
            for sub in re.split(r"(`[^`]+`)", inner):
                if sub:
                    out.append((sub.strip("`"), "boldcode" if sub.startswith("`") else "bold"))
        elif part.startswith("`"):
            out.append((part[1:-1], "code"))
        elif part.startswith("*"):
            out.append((part[1:-1], "italic"))
        else:
            out.append((part, "plain"))
    return out


def _wrap(md: str, width: int):
    """Wrap styled runs into lines of at most ``width`` characters."""
    words = []
    for text, style in _spans(md):
        for w in re.split(r"( )", text):
            if w:
                words.append((w, style))
    lines, cur, n = [], [], 0
    for w, style in words:
        if n + len(w) > width and w != " " and cur:
            while cur and cur[-1][0] == " ":
                cur.pop()
            lines.append(cur)
            cur, n = [], 0
        if w == " " and not cur:
            continue
        cur.append((w, style))
        n += len(w)
    if cur:
        lines.append(cur)
    return lines


def _tspans(runs) -> str:
    style = {
        "plain": "", "bold": ' font-weight="700"', "italic": ' font-style="italic"',
        "code": f' font-family="{MONO}" fill="{INK_900}"',
        "boldcode": f' font-family="{MONO}" font-weight="700" fill="{INK_900}"',
    }
    merged = []
    for text, s in runs:
        if merged and merged[-1][1] == s:
            merged[-1] = (merged[-1][0] + text, s)
        else:
            merged.append((text, s))
    return "".join(f"<tspan{style[s]}>{escape(t)}</tspan>" for t, s in merged)


def session_svg() -> Path:
    data = json.loads((OUT / "session-claude-code.json").read_text(encoding="utf-8"))
    answer = data["answer"].splitlines()
    n = len(answer)
    keep = [(a % n, b % n) for a, b in SESSION_KEEP]

    rows = []  # (kind, payload)
    last = -1
    for a, b in keep:
        if a > last + 1:
            rows.append(("gap", None))
        for i in range(a, b + 1):
            line = answer[i]
            if not line.strip():
                rows.append(("blank", None))
                continue
            bullet = line.startswith("- ")
            body = line[2:] if bullet else line
            for j, runs in enumerate(_wrap(body, WRAP - (3 if bullet else 0))):
                rows.append(("bullet" if bullet and j == 0 else ("indent" if bullet else "text"),
                             runs))
        last = b
    if last < n - 1:
        rows.append(("gap", None))

    prompt_lines = _wrap(data["prompt"], WRAP - 8)
    calls = data["regulog_tool_calls"]

    y = PAD
    parts = []
    # Header
    parts.append(f'<text x="{PAD}" y="{y + 16}" font-family="{SERIF}" font-size="18" '
                 f'font-weight="700" fill="{INK}">Claude Code <tspan fill="{GOLD_600}">+ the '
                 f'regulog plugin</tspan></text>')
    parts.append(f'<text x="{WIDTH - PAD}" y="{y + 16}" text-anchor="end" font-family="{SANS}" '
                 f'font-size="12" fill="{MUTED}">a real session, {escape(data["date"])} · '
                 f'answer trimmed where marked …</text>')
    y += 34
    parts.append(f'<line x1="{PAD}" y1="{y}" x2="{WIDTH - PAD}" y2="{y}" stroke="{RULE}"/>')
    y += 18
    # User bubble (right-aligned)
    bw = WIDTH - 2 * PAD - 80
    bh = 22 + LINE_H * len(prompt_lines)
    bx = WIDTH - PAD - bw
    parts.append(f'<rect x="{bx}" y="{y}" width="{bw}" height="{bh}" rx="14" fill="{INK}"/>')
    ty = y + 26
    for runs in prompt_lines:
        parts.append(f'<text x="{bx + 18}" y="{ty}" font-family="{SANS}" font-size="{BODY_PX}" '
                     f'fill="{PAPER}">{_tspans(runs)}</text>')
        ty += LINE_H
    y += bh + 22
    # Tool calls
    parts.append(f'<text x="{PAD}" y="{y}" font-family="{SANS}" font-size="12" fill="{MUTED}">'
                 f'Skill: {escape(data["skill"])} · regulog MCP tools called:</text>')
    y += 20
    for c in calls:
        args = c["arguments"]
        shown = {k: v for k, v in args.items() if k in ("pack", "pack_id", "include_draft_rules")}
        label = ", ".join(f"{k}={json.dumps(v, ensure_ascii=False)}" for k, v in shown.items())
        parts.append(f'<text x="{PAD + 12}" y="{y}" font-family="{MONO}" font-size="12.5" '
                     f'fill="{GOLD_600}">→ {escape(c["tool"])}<tspan fill="{MUTED}">'
                     f'({escape(label)})</tspan></text>')
        y += 19
    y += 12
    # Assistant answer
    top = y
    body = []
    ty = y + 26
    for kind, runs in rows:
        if kind == "blank":
            ty += LINE_H * 0.5
            continue
        if kind == "gap":
            body.append(f'<text x="{PAD + 20}" y="{ty}" font-family="{SANS}" font-size="16" '
                        f'font-weight="700" fill="{GOLD_600}">…</text>')
            ty += LINE_H
            continue
        x = PAD + 20 + (16 if kind in ("bullet", "indent") else 0)
        if kind == "bullet":
            body.append(f'<text x="{PAD + 22}" y="{ty}" font-family="{SANS}" '
                        f'font-size="{BODY_PX}" fill="{GOLD_600}">•</text>')
        body.append(f'<text x="{x}" y="{ty}" font-family="{SANS}" font-size="{BODY_PX}" '
                    f'fill="{INK_900}">{_tspans(runs)}</text>')
        ty += LINE_H
    ah = ty - top
    parts.append(f'<rect x="{PAD}" y="{top}" width="{WIDTH - 2 * PAD - 40}" height="{ah}" rx="14" '
                 f'fill="#ffffff" stroke="{RULE}"/>')
    parts.extend(body)
    y = ty + 18
    parts.append(f'<text x="{PAD}" y="{y}" font-family="{SANS}" font-size="11.5" fill="{MUTED}">'
                 f'Claude Code {escape(data.get("claude_code_version") or "")} · regulog '
                 f'{escape(data["regulog_commit"])} · transcript: '
                 f'documentation/docs/assets/readme/session-claude-code.json</text>')
    height = int(y + PAD - 6)
    svg = (f'<svg xmlns="http://www.w3.org/2000/svg" width="{WIDTH}" height="{height}" '
           f'viewBox="0 0 {WIDTH} {height}" role="img" aria-labelledby="t">'
           f'<title id="t">A real Claude Code session using the regulog plugin</title>'
           f'<rect x="1" y="1" width="{WIDTH - 2}" height="{height - 2}" rx="16" fill="{PAPER}" '
           f'stroke="{RULE}" stroke-width="2"/>' + "".join(parts) + "</svg>\n")
    path = OUT / "session-claude-code.svg"
    path.write_text(svg, encoding="utf-8")
    return path


def main(argv: list) -> int:
    which = set(argv) or {"demo", "session"}
    OUT.mkdir(parents=True, exist_ok=True)
    if "demo" in which:
        p = demo_svg()
        print(f"wrote {p.relative_to(ROOT)} ({p.stat().st_size // 1024} KB)")
    if "session" in which:
        p = session_svg()
        print(f"wrote {p.relative_to(ROOT)} ({p.stat().st_size // 1024} KB)")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
