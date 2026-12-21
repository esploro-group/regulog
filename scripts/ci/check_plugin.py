#!/usr/bin/env python3
"""Check the Claude Code / Codex plugin files without any third-party package.

    python3 scripts/ci/check_plugin.py

Checks that the manifests parse and agree, that every skill has a SKILL.md
with a `name` matching its folder and a `description`, and that every command
has a description. The project skills in `.claude/skills/` (the ones
`RegulogAgentOptions.DEFAULT_SKILLS` loads) get the same front matter check. `claude plugin validate .` is the full check; this one runs
in CI without the claude CLI.
"""

import json
import os
import re
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
EXPECTED_SKILLS = {"regulog-check", "regulog-guard-agent", "regulog-audit"}
EXPECTED_PROJECT_SKILLS = {
    "regulation-retriever",
    "compliance-proof-generator",
    "proof-executor",
    "response-grounding",
}
errors = []


def load(rel):
    try:
        with open(os.path.join(ROOT, rel), encoding="utf-8") as f:
            return json.load(f)
    except (OSError, ValueError) as e:
        errors.append(f"{rel}: {e}")
        return {}


def frontmatter(rel):
    with open(os.path.join(ROOT, rel), encoding="utf-8") as f:
        text = f.read()
    m = re.match(r"---\n(.*?)\n---\n(.*)", text, re.S)
    if not m:
        errors.append(f"{rel}: no YAML frontmatter")
        return {}, ""
    fields = {}
    for line in m.group(1).splitlines():
        key, sep, value = line.partition(":")
        if sep and not line.startswith(" "):
            value = value.strip()
            # A plain (unquoted) YAML value may not contain ": " or " #";
            # strict YAML readers reject the first and truncate at the second.
            if value[:1] not in ("'", '"', "|", ">") and (": " in value or " #" in value):
                errors.append(f"{rel}: {key.strip()} is not valid YAML; quote the value")
            fields[key.strip()] = value
    return fields, m.group(2)


def check_skills(folder, expected):
    path = os.path.join(ROOT, folder)
    found = set(os.listdir(path)) if os.path.isdir(path) else set()
    for missing in sorted(expected - found):
        errors.append(f"{folder}/{missing}/SKILL.md is missing")
    for skill in sorted(found):
        rel = f"{folder}/{skill}/SKILL.md"
        if not os.path.isfile(os.path.join(ROOT, rel)):
            errors.append(f"{rel} is missing")
            continue
        fields, body = frontmatter(rel)
        if fields.get("name") != skill:
            errors.append(f"{rel}: name {fields.get('name')!r} does not match its folder")
        if not fields.get("description"):
            errors.append(f"{rel}: no description")
        if len(body.splitlines()) > 150:
            errors.append(f"{rel}: over 150 lines; link to the docs instead of copying them")
    return found


plugin = load(".claude-plugin/plugin.json")
market = load(".claude-plugin/marketplace.json")
mcp = load(".mcp.json")

name = plugin.get("name")
if not name or not re.fullmatch(r"[a-z0-9][a-z0-9-]*", name):
    errors.append(f"plugin.json: name {name!r} is not kebab-case")
for field in ("name", "owner", "plugins"):
    if field not in market:
        errors.append(f"marketplace.json: missing {field}")
entries = [p for p in market.get("plugins", []) if p.get("name") == name]
if len(entries) != 1:
    errors.append(f"marketplace.json: expected one entry named {name!r}")
elif entries[0].get("source") not in ("./", "."):
    errors.append("marketplace.json: the regulog entry's source should be the repository root, \"./\"")

server = mcp.get("mcpServers", {}).get("regulog")
if not server:
    errors.append(".mcp.json: no mcpServers.regulog entry")
elif "regulog" not in " ".join([server.get("command", "")] + server.get("args", [])):
    errors.append(".mcp.json: the regulog server does not run regulog")

found = check_skills("skills", EXPECTED_SKILLS)
project_skills = check_skills(".claude/skills", EXPECTED_PROJECT_SKILLS)

commands_dir = os.path.join(ROOT, "commands")
for cmd in sorted(os.listdir(commands_dir)) if os.path.isdir(commands_dir) else []:
    if cmd.endswith(".md") and not frontmatter(f"commands/{cmd}")[0].get("description"):
        errors.append(f"commands/{cmd}: no description")

if errors:
    print("\n".join("FAIL " + e for e in errors))
    sys.exit(1)
print(
    f"ok   plugin {name}: {len(found)} skills, {len(project_skills)} project skills, "
    "manifests and .mcp.json parse"
)
