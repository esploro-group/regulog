# CLI commands

The `regulog` command ships in `regulog-cli`. Run `regulog` with no arguments for an overview,
`regulog COMMAND --help` for a command's options, and `regulog guide` for a one-screen summary
written for coding agents.

From a checkout (nothing is on PyPI yet):

```bash
uv sync --all-packages --all-extras
uv run regulog --help
```

## Global options

| Option | Description |
| --- | --- |
| `--json` | Emit JSON on every subcommand that supports it. Logs go to stderr. |
| `--config PATH` | A TOML config file overriding `./regulog.toml` and `~/.regulog/config.toml`. |
| `--log-level`, `--log-format` | `DEBUG`/`INFO`/`WARNING`/`ERROR`; `text` or `json`. |
| `-q`, `--quiet` / `--verbose` | Lower the log level to WARNING / raise it to DEBUG. |

Every data command also accepts `--json` after the command name.

## Exit codes

| Code | Meaning |
| --- | --- |
| `0` | Released (compliant), or the command succeeded. |
| `1` | Not released: the verdict is `blocked`, `escalated` or `refused`; or a replay did not reproduce. |
| `2` | Invalid input or arguments. |
| `3` | An optional component is missing; an install hint is printed to stderr. |

## Try it

| Command | What it does |
| --- | --- |
| `regulog demo [--json] [--proof-dir DIR]` | Offline tour, no API keys: a blocked and a released promotion with derivations and audit trails, a proof replay, a LangGraph agent's tool call blocked, a fail-closed escalation, two engines disagreeing. |
| `regulog guide [--json]` | Commands, inputs, the verdict JSON shape and exit codes, for coding agents. |
| `regulog samples [PACK] [--json]` | List the bundled sample packs (`crypto-promotions`, `suitability`, `fca-conduct`) and scenarios, or show one pack's rules with their Datalog. |
| `regulog ui [--host 127.0.0.1] [--port 8765] [--no-browser] [--proof-dir DIR]` | Start the local web UI and open the browser. `--port 0` picks a free port. A non-loopback `--host` prints a warning: the UI has no authentication. |

## Verify

```bash
regulog verify --sample crypto-promotions \
  --scenario "Get a £50 bonus when you buy your first Bitcoin!" --client '{"is_retail": true}'
regulog verify --example promotion-blocked --json
regulog verify --rules-file examples/data/fca_sample_regulations.json \
  --scenario "Put £50,000 of my savings into Bitcoin" \
  --client '{"knowledge_score": 2, "is_retail": true}' --persist ./proofs
```

| Option | Description |
| --- | --- |
| `--scenario TEXT` | The request, draft promotion or agent action to check. |
| `--client JSON` | Client profile: a JSON literal, `@path` or `-` for stdin. Fields: `knowledge_score` (1-5), `is_retail`, `risk_tolerance` (`low`/`medium`/`high`), `liquid_assets`, `age`. |
| `--sample PACK` | Check against a bundled sample pack (illustrative paraphrases). |
| `--example ID` | Run a ready-made scenario (see `regulog samples`). |
| `--rules-file PATH` | A JSON list of regulations (`[{id, text}, ...]` or `{"regulations": [...]}`), checked with the built-in keyword verifier. |
| `--rules-pack ID` | An installed rule pack (entry-point group `regulog.rule_packs`). |
| `--promotion JSON` | Optional promotion details. |
| `--persist DIR` | Also write a replayable proof record to `DIR`. |
| `--json` | Print the verdict as `regulog.verdict/v1` JSON. |

With no rules at all, the verdict is `escalated` and the exit code is 1. See
[Using regulog from a coding agent](coding-agents.md) for the verdict JSON.

## Replay

```bash
regulog replay ./proofs/REGULOG-....json [--rules-file FILE | --rules-pack ID] [--json]
```

Re-runs a stored proof record from its inputs and reports whether the rule-pack digest and the
verdict match. Exit 1 if it does not reproduce.

## Verify a record

```bash
regulog verify-record ./proofs/REGULOG-....json [--json]
regulog verify-record ./proofs/ [--json]
```

Checks that a stored proof record has not been edited since it was written. Every record
written by `--persist` (or `write_proof`) carries `record_sha256`: the SHA-256 of the record's
canonical JSON (sorted keys, no whitespace, UTF-8) without that field. The status is `valid`,
`tampered` (exit 1) or `no_hash` for records written before the field was added (exit 0; such
a record cannot be checked for edits). This does not re-run the verdict; `regulog replay` does.
`proof_id` is a unique id, not a content hash.

For a directory, the command checks `*.json` files in filename order without descending
into subdirectories. It prints one line per file, then totals. With `--json`, `records`
contains the single-file results with a `file` name added, and `summary` counts `total`,
`valid`, `tampered`, `no_hash` and `invalid`. An unreadable file or a file that is not a
JSON object gets an `invalid` result with an `error`; checking continues.

Any `tampered` record makes the command exit 1. Otherwise it exits 2 for invalid input or
no matching files, and 0 for valid or hashless records. To require a hash on every record,
also check that `summary.no_hash` is zero.

### Chained records

```bash
regulog verify-record ./proofs/ --chain [--order-by seq] [--genesis HASH] [--json]
```

A folder of records can be hash-chained: each record carries `prev_record_sha256` (the
previous record's `record_sha256`) and the first record starts at 64 zeros or the supplied
`--genesis` hash. `--chain` orders records by `--order-by` (default `seq` when present,
otherwise `evaluated_at`), checks each record's own hash as above, then checks every link.
Records without `prev_record_sha256` are invalid input in chain mode, not skipped, as are
records without `record_sha256` and duplicate order values (reason `ambiguous order`).

The status is `valid` (exit 0), `tampered` (exit 1, naming the first bad record and why:
`edited`, `missing link`, `out of order` or `genesis mismatch`), or `invalid` (exit 2).
voicegate is the first producer of chained records (`prev_record_sha256`, #27).

## Rules, regimes and scenarios

| Command | What it does |
| --- | --- |
| `regulog rules list` / `show ID` | Installed rule packs and their metadata. |
| `regulog rules pack DIR` | Bundle a directory of regulation JSON files into a versioned pack. |
| `regulog rules sign` / `verify` | Detached RSA-PSS signature; check the content hash and signature. |
| `regulog regimes list` / `info REGIME` | Jurisdictions known through installed rule packs. |
| `regulog scenarios list` / `run --suite ID` | Installed scenario suites, run through `ComplianceVerifier`. |

No rule packs ship in this repository; these commands list what you have installed.

## Pipeline and indexing

| Command | What it does |
| --- | --- |
| `regulog process PDF [--vertical V] [--output FILE] [--json]` | Extract candidate rules from a regulatory PDF into a rule set for review. |
| `regulog quality RULE_SET [--verbose] [--json]` | Score a rule set against quality metrics. |
| `regulog index --input CORPUS --output DIR [--backend zvec] [--json]` | Build a semantic index for regulation retrieval. |

## Project and installation

| Command | What it does |
| --- | --- |
| `regulog init NAME [--force]` | Scaffold a new compliance project. |
| `regulog doctor [--json]` | Check which regulog components and optional extras are installed. |
| `regulog version [--json]` | Versions of `regulog-cli` and the workspace packages. |

## Server

`regulog-server` (in the `regulog-server` package) serves the HTTP API:

```bash
regulog-server --host 127.0.0.1 --port 8080   # OpenAPI docs at http://127.0.0.1:8080/docs
```

It has no authentication by default; see the
[server README](https://github.com/esploro-group/regulog/blob/main/packages/regulog-server/README.md).
