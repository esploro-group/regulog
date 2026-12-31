---
name: regulog-check
description: Gate an AI agent's proposed finance action with regulog, which runs it against a Datalog rule pack (its own packs or carveout's) and returns released, blocked, escalated or refused with a replayable proof record. Use when someone asks whether their agent may take an action through regulog (for example "Run this promotion through regulog", "Would regulog let my agent recommend Bitcoin to this client?", "Which rule pack rule blocks this?"), names a regulog rule pack, or asks to see what regulog does. Not for a one-off question about whether a promotion, offering or resale is allowed under UK, EU or US rules with no agent and no regulog involved — that is carveout-check's job.
---

# Check an action with regulog

regulog checks a proposed action against rules and returns a verdict: `released` (the only one to act on), `blocked` (a rule fired), `escalated` (regulog cannot vouch for it; a person must review) or `refused` (two engines disagreed). Use the `regulog` MCP tools; never decide the verdict yourself.

If the regulog tools are missing, stop: say so, point to the setup guide (https://github.com/esploro-group/regulog/blob/main/documentation/docs/integrations/agent-harnesses.md) or `/regulog:doctor`, and do not offer your own compliance verdict instead.

## Steps

1. **Pick the rules.** Call `list_rule_packs`.
   - Statute text: a `carveout:` pack that fits the jurisdiction and activity (for example `carveout:uk-financial-promotion` for a UK promotion, `carveout:eu-mica-casp` for an EU crypto service). Needs regulog-carveout; if `carveout_packs` is empty, say so.
   - Illustrative only: the sample packs `crypto-promotions` (crypto promotions), `suitability` (recommendations to a client) and `fca-conduct`. Use them to show how regulog works, and say they are paraphrases written for a demo.
   - The user's own rules: `rules_file` with a JSON list of `{id, text}`.
   - "Show me what regulog does": call `run_demo` and summarise each step's verdict.
2. **Gather the inputs.** Put the exact draft or action in `text`. Build `client_profile` only from what the user told you (`is_retail`, `knowledge_score` 1-5, `risk_tolerance` low/medium/high, `liquid_assets`, `age`). For a carveout pack, call `describe_rule_pack` and pass in `facts` only what the user confirmed. Never guess a fact to get a better verdict.
3. **Check.** Call `check_action`. Add `save_proof_to` (for example `regulog-proofs`) when the user wants a record. It returns a compact summary by default; pass `detail: "full"` only when you need every finding, the `derivation_steps` or each unknown fact by name.
4. **Report**, quoting the tool output:
   - the verdict in plain words, first;
   - for `blocked`: each rule in `regulations_cited` and what the violation means (`violations`; `derivation_steps` with `detail: "full"`);
   - for carveout packs: the verbatim provisions from `cited_provisions` (with `detail: "full"`: `result.carveout.findings`), the `decision_id` and `pack_digest`;
   - for `escalated`: the `escalation_reasons`. If facts are unknown, group them into a few plain questions for the user rather than listing every id;
   - `profile_defaults`: fields you did not supply, which are not evidence;
   - the `proof_id` (and the proof file path, if saved).
5. **Caveat, every time.** Say which rules were used. Sample rules are illustrative paraphrases; carveout packs are drafts with no legal review, and by default only approved rules count, so today's packs usually escalate. You may rerun with `include_draft_rules: true` to show what the draft rules say, labelled as such. A regulog verdict is not legal advice.

## Do not

- Do not reword a blocked draft and call it compliant without checking it again with `check_action`.
- Do not present `escalated` or `refused` as a pass.
- Do not invent rule ids, statute text, verdicts or ids.

Reference: `guide` (the tool) or `regulog guide`; verdict fields in [AGENTS.md](https://github.com/esploro-group/regulog/blob/main/AGENTS.md).
