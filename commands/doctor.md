---
description: Check that regulog and its MCP server are installed and working
allowed-tools: Bash(regulog --help), Bash(command -v regulog)
---

Check the regulog setup and report each step as ok or failed, with the fix for anything that failed:

1. Run `command -v regulog`. If it is missing, the fix is `uv tool install 'regulog-cli[mcp,carveout] @ git+https://github.com/esploro-group/regulog#subdirectory=packages/regulog-cli'` (uv and Python 3.10+), then restart the session. Stop here if it is missing.
2. Check that the regulog MCP tools are available to you (`list_rule_packs`, `describe_rule_pack`, `check_action`, `replay_proof`, `run_demo`, `guide`). If they are not, say so and suggest `/mcp` to see the server's status.
3. Call `check_action` with `example` `promotion-blocked` and report the verdict (expected: `blocked`) and the rules cited.
4. Call `list_rule_packs` and report how many sample packs and carveout packs there are. No carveout packs means regulog-carveout is not installed; the fix is the install command in step 1.

Do not save proof records during this check.
