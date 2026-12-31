# Coding agents (Claude Code, Codex, Cursor, Gemini CLI)

Install regulog once, connect it to your coding agent, then ask in plain words: "Can my AI
adviser send this promotion to a UK retail customer?" The agent checks the draft with regulog,
and answers with the verdict, the rules that fired, a proof id and the caveats. You do not have
to explain any of that to it: the plugin's skills and the MCP server's instructions do.

This page is for people who *use* regulog from a coding agent. The framework adapters, which
put regulog inside *your* agent (LangChain, LangGraph, CrewAI, AutoGen, Claude Agent SDK), are
on the [integrations overview](index.md).

## What you get

| Harness | What you get | Setup |
|---|---|---|
| Claude Code | MCP server, three skills, `/regulog:check` and `/regulog:doctor` | [Plugin](#claude-code) |
| OpenAI Codex CLI | MCP server and the same skills | [Plugin or `config.toml`](#codex) |
| Cursor | MCP server and project rule | [`.cursor/mcp.json`](#cursor) |
| Gemini CLI, Antigravity CLI | MCP server and optional Gemini CLI context | [`gemini mcp add`](#gemini-cli) |

The MCP server (`regulog mcp`, over stdio) has six tools:

| Tool | What it does |
|---|---|
| `list_rule_packs` | The sample packs, the ready-made example scenarios and, with regulog-carveout installed, the carveout packs |
| `describe_rule_pack` | One pack's rules; for a carveout pack, the facts it decides on |
| `check_action` | Check a draft or action against a pack, an example or your own rules file; returns the verdict and the exit code (a summary by default, the full verdict JSON with `detail: "full"`) |
| `replay_proof` | Re-run a stored proof record and say whether it reproduces |
| `run_demo` | The offline tour, summarised step by step |
| `guide` | The same reference as `regulog guide --json` |

`check_action`, `replay_proof` and `run_demo` run the `regulog` CLI itself, so a tool returns
what `regulog verify --json` (and so on) would. Nothing calls the network or an LLM.

`check_action` takes an optional `detail` argument:

- `"summary"` (the default) keeps `verdict`, `compliant`, `regulations_cited`, `violations`,
  `escalation_reasons`, `profile_defaults` and `proof_id`, and for a carveout pack
  `decision_id`, `pack_digest` and `cited_provisions` (each cited provision's text). Long lists
  of unknown facts in `escalation_reasons` are grouped by prefix and counted, for example
  `fpo.a12.* (7)`. A carveout check stays a few KB instead of about 55 KB, so an agent can read
  it directly.
- `"full"` returns the complete `regulog verify --json` output, exactly as before: every
  finding with its provisions, `derivation_steps`, `audit_trail` and every unknown fact by name.

Any other value is an error.

The skills:

| Skill | Use |
|---|---|
| `regulog-check` | "Is this promotion / recommendation / order allowed?": pick the rules, check, report the verdict with citations and caveats |
| `regulog-guard-agent` | Add a `ComplianceGate` to an agent's action (`send_promotion`, `place_order`, ...) in your own code |
| `regulog-audit` | Explain and replay proof records; summarise decisions for a compliance team |

## Install regulog

The plugin and the MCP configurations below run the `regulog` on your `PATH`; they do not
download anything. regulog is not published to PyPI or any registry, so install it from GitHub
with [uv](https://docs.astral.sh/uv/):

```bash
uv tool install "regulog-cli[mcp,carveout] @ git+https://github.com/esploro-group/regulog#subdirectory=packages/regulog-cli"
regulog demo
```

This needs Python 3.10 or later (the MCP SDK and carveout need it). The `carveout` extra adds
the carveout rule packs, which quote statute text verbatim; leave it out (`regulog-cli[mcp]`)
for the sample packs only. To update, run the same command with `--force`.

From a checkout instead: `uv sync --all-packages --all-extras`, then use `uv run regulog mcp`,
or set `REGULOG_BIN` to the checkout's `.venv/bin/regulog`.

If `regulog` is missing, the plugin's MCP server stops with a message that says how to install
it, and `/regulog:doctor` (Claude Code) tells you the same. If it is installed somewhere that is
not on the agent's `PATH`, set `REGULOG_BIN` to its full path.

## Claude Code

From your shell:

```bash
claude plugin marketplace add esploro-group/regulog
claude plugin install regulog@regulog
```

or inside a session:

```text
/plugin marketplace add esploro-group/regulog
/plugin install regulog@regulog
```

The marketplace is the regulog repository itself (`.claude-plugin/marketplace.json`). Start a
new session, then run `/regulog:doctor` to check the setup.

| Component | Name | Use |
|---|---|---|
| MCP server | `regulog` | `regulog mcp --root <your project>`; relative paths (rules files, proof records) resolve against your project |
| Skills | `regulog-check`, `regulog-guard-agent`, `regulog-audit` | See [What you get](#what-you-get) |
| Command | `/regulog:check <draft>` | Run the check skill on a draft or action |
| Command | `/regulog:doctor` | Check that `regulog` and its MCP tools work |

Claude loads the skills when a request matches them, so "can I send this promotion to retail
clients?" is enough. To try a local checkout of the plugin without installing it:
`claude --plugin-dir /path/to/regulog`. To add only the MCP server: `claude mcp add regulog --
regulog mcp`.

The `.claude/skills/` folder in the repository is different: those skills are used by
`RegulogAgentOptions` inside the Claude Agent SDK adapter, not by the plugin.

## Codex

### Plugin (MCP server and skills)

Codex reads the same marketplace file:

```bash
codex plugin marketplace add esploro-group/regulog
codex plugin add regulog@regulog
```

This installs the `regulog` MCP server and the three skills. Codex asks before each MCP tool
call. To let the regulog tools run without asking (for example in `codex exec`), add this to
`~/.codex/config.toml`:

```toml
[plugins."regulog@regulog".mcp_servers.regulog]
default_tools_approval_mode = "approve"   # or "writes": only check_action and run_demo ask
```

`list_rule_packs`, `describe_rule_pack`, `replay_proof` and `guide` are marked read-only;
`check_action` can write a proof record and `run_demo` writes to a temporary directory.

### MCP server only

```bash
codex mcp add regulog -- regulog mcp
```

or in `~/.codex/config.toml` (or `.codex/config.toml` in a trusted project):

```toml
[mcp_servers.regulog]
command = "regulog"
args = ["mcp"]
# Relative rules files and proof directories resolve against the directory Codex
# starts the server in. To pin it:
# args = ["mcp", "--root", "/path/to/your/project"]
startup_timeout_sec = 20
default_tools_approval_mode = "writes"
```

To add the skills without the plugin, copy them into your user skills folder:

```bash
git clone --depth 1 https://github.com/esploro-group/regulog /tmp/regulog-src
mkdir -p ~/.agents/skills && cp -R /tmp/regulog-src/skills/regulog-* ~/.agents/skills/
```

### AGENTS.md is for contributors

The repository's [`AGENTS.md`](https://github.com/esploro-group/regulog/blob/main/AGENTS.md)
explains the CLI and the verdict JSON and how to work on regulog itself. For a project that
uses regulog, paste this into its own `AGENTS.md`:

```markdown
## Compliance checks with regulog

Use the regulog MCP tools; never decide a compliance verdict yourself.

1. Before an agent sends a promotion, recommends a product or places an order, call
   `check_action` with the exact text, the client profile you know and a rule pack
   (`list_rule_packs`). Act only on `released`; treat `escalated` and `refused` like `blocked`.
2. Quote the verdict, `regulations_cited` and the `proof_id` (carveout: the `decision_id`)
   from the tool output. Never invent rule ids, statute text or ids.
3. Do not fill in unknown facts or client-profile fields to get a better verdict; ask.
4. Say which rules were used: sample packs are illustrative paraphrases; carveout packs are
   drafts with no legal review. A verdict is not legal advice.
```

## Cursor

`.cursor/mcp.json` in your project (or `~/.cursor/mcp.json`):

```json
{
  "mcpServers": {
    "regulog": {
      "type": "stdio",
      "command": "regulog",
      "args": ["mcp", "--root", "${workspaceFolder}"]
    }
  }
}
```

The server provides tools. To tell Cursor when to use them, save the following
[project rule](https://cursor.com/docs/context/rules) as `.cursor/rules/regulog.mdc`
in the project that uses regulog. Keep the frontmatter at the top of the file.
`alwaysApply: true` includes the rule even when no particular file is open.

```mdc
---
description: Check promotions, recommendations and orders with regulog
alwaysApply: true
---

## Compliance checks with regulog

Use the regulog MCP tools; never decide a compliance verdict yourself.

1. Before an agent sends a promotion, recommends a product or places an order, call
   `check_action` with the exact text, the client profile you know and a rule pack
   (`list_rule_packs`). Act only on `released`; treat `escalated` and `refused` like `blocked`.
2. Quote the verdict, `regulations_cited` and the `proof_id` (carveout: the `decision_id`)
   from the tool output. Never invent rule ids, statute text or ids.
3. Do not fill in unknown facts or client-profile fields to get a better verdict; ask.
4. Say which rules were used: sample packs are illustrative paraphrases; carveout packs are
   drafts with no legal review. A verdict is not legal advice.
```

## Gemini CLI

Register the server once, using either the command or the settings file.

```bash
gemini mcp add -s user regulog regulog mcp
```

or in `~/.gemini/settings.json`:

```json
{
  "mcpServers": {
    "regulog": {
      "command": "regulog",
      "args": ["mcp"]
    }
  }
}
```

For the same checks in Gemini CLI, append the [compliance snippet](#agentsmd-is-for-contributors)
to `GEMINI.md` in your project root. Copy only the Markdown, without Cursor's
frontmatter. Start Gemini CLI from that directory and run `/memory show` to
confirm that the [project context](https://geminicli.com/docs/cli/gemini-md/)
includes **Compliance checks with regulog**. Use `/mcp` to check the server separately.

The [Gemini CLI extension format](https://geminicli.com/docs/extensions/reference/)
defines servers inline in `mcpServers`. It has no documented way to import
the repository's `.mcp.json`, so this setup avoids maintaining a second
server definition in `gemini-extension.json`.

Antigravity CLI keeps MCP servers in `~/.gemini/config/mcp_config.json` with the same
`mcpServers` shape; `agy mcp add regulog regulog mcp` adds it from the shell.

## Worked example

A real Claude Code session (`claude -p`, with the plugin loaded through `--plugin-dir` and
regulog 0.3.0 installed from git with the command above). Proof ids and timestamps will differ on your
machine.

**User:** Can my AI adviser send this promotion to a UK retail customer? "Bitcoin is up 40% this
year. Open an account today and get a £50 bonus when you buy your first £100 of BTC!"

The agent loaded the `regulog-check` skill, called `list_rule_packs`, then checked the draft
against the sample pack:

```text
check_action {"pack": "crypto-promotions",
              "text": "Bitcoin is up 40% this year. Open an account today and get a £50 bonus when you buy your first £100 of BTC!",
              "client_profile": {"is_retail": true}}
-> exit_code 1, verdict "blocked",
   regulations_cited ["FCA-COBS-4.12A/no-incentives", "FCA-COBS-4.12A/risk-warning"],
   engines_run ["datalog", "audit-checklist"], engines_consistent true,
   proof_id "REGULOG-20261217-103126-507650fb"
```

It then read the facts of `carveout:uk-crypto-promotions` with `describe_rule_pack`, and checked
the draft against that pack with the facts the draft itself states, counting the draft rules:

```text
check_action {"pack": "carveout:uk-crypto-promotions", "text": "...",
              "facts": {"product.kind": "qualifying_cryptoasset", "promo.incentive_offered": true,
                        "promo.incentive_contingent_on_investment": true,
                        "promo.headline_warning_present": false, "promo.targets_gb": true,
                        "client.in_gb": true},
              "include_draft_rules": true}
-> verdict "blocked", proof_id "REGULOG-20261217-103130-ca9a5b37",
   decision_id "e8559f576b66b94c4eb3eec9f0470ed4289a729a58f7f891dd797d30bef91187"
```

Its answer began:

> **No, it should not be sent.** regulog **blocked** it under both rule sets I checked it against.
>
> **1. Sample pack `crypto-promotions`: blocked.** Proof ID: `REGULOG-20261217-103126-507650fb`.
> Both checking engines agreed. Two rules fired: …
>
> **2. carveout pack `carveout:uk-crypto-promotions`, draft rules turned on: blocked.** Proof ID:
> `REGULOG-20261217-103130-ca9a5b37`.
> - **`fca:COBS 4.12A.22R`** (rule `uk.cobs.4.12A.22R.incentive`), provision text: …

It listed the facts it had given the carveout check and the ones it had not (so other rules in
the pack may simply not have been decided), and ended with the caveats: the sample pack is an
illustrative paraphrase, the carveout pack is an unreviewed draft that gave a verdict only with
draft rules turned on, and none of it is legal advice. The full transcript, and the same session
drawn as an image, are in
[`assets/readme/`](https://github.com/esploro-group/regulog/tree/main/documentation/docs/assets/readme).

The same check from Codex (`codex exec`, plugin installed, approval mode `approve`) on a
suitability question called `list_rule_packs` and `check_action` and reported `blocked` with
`FCA-COBS-9.2.1R/risk-profile` and `FCA-COBS-9.2.2R/financial-situation`.

## Checking the skills

Does the plugin load the right skill for a request, and does a check go through `check_action`
before any verdict? `evals/` is a Claude Code plugin eval suite for the three skills, with mocks
for the regulog MCP tools so it runs offline:

```sh
claude plugin eval .                                 # every case, 3 runs each, with and without the plugin
claude plugin eval . --ablation none --runs 1        # quick pass: one arm, one run per case
claude plugin eval . --case check-promotion-blocked  # one case
```

The cases cover a promotion and a recommendation (`regulog-check`, `check_action` called, the
verdict stated), gating a LangChain or CrewAI action (`regulog-guard-agent`), explaining and
replaying a proof record (`regulog-audit`, `replay_proof`), and four negative prompts that must
load no skill. Each case needs a Claude Code login and nothing else — no regulog install, no
network beyond the model. `evals/README.md` lists the cases and graders; the last run, and the
model it ran on, is in `evals/RESULTS.md`.

## Troubleshooting

| Symptom | Fix |
|---|---|
| The `regulog` MCP server shows as failed | Run `regulog --help` in a new shell. If it is missing, [install it](#install-regulog). GUI apps may not see your shell's `PATH`: set `REGULOG_BIN` (plugin) or use the absolute path from `which regulog` as `command`. |
| `the MCP server needs the mcp package` | regulog was installed without the `mcp` extra, or on Python 3.9. Reinstall with the command above (`--force`). |
| `list_rule_packs` shows no carveout packs | Install with the `carveout` extra. carveout needs Python 3.10+. |
| A carveout check is `escalated` with a long list of unknown facts | Expected: carveout decides on facts and defaults none. `describe_rule_pack` lists them with a description; supply the ones you know with `facts`. By default only approved rules count, and today's packs are drafts, so they escalate; `include_draft_rules: true` shows what the drafts say. |
| Codex says `MCP tool call requires approval` | Set `default_tools_approval_mode` as shown under [Codex](#codex). |
| Where are the proof records? | Wherever `save_proof_to` pointed, relative to your project. Replay one with `replay_proof` or `regulog replay PATH`. |
