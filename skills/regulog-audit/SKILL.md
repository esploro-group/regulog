---
name: regulog-audit
description: Explain or verify regulog's audit trail. Use when someone asks why an agent's action was blocked or allowed, wants to see or replay a regulog proof record, asks whether a past decision still holds with today's rules, or wants an audit-ready summary of regulog decisions for a compliance team.
---

# Read and replay regulog proof records

Every regulog verdict can be saved as a proof record: the inputs, the verdict, the derivation (which rule fired on which facts) and the SHA-256 of the rule pack. Replaying it reruns the check and reports whether the rules or the verdict changed.

## Steps

1. **Find the records.** Ask where they are, or look for `regulog-proofs/`, `proofs/` or `*.json` files with a `proof_id` starting `REGULOG-`. Records from a carveout pack carry a `decision_id` too.
2. **Replay each one** with the `replay_proof` tool (or `regulog replay PATH --json`). `exit_code` 0 means it reproduced; 1 means something changed; read `differences`.
3. **Explain a decision** from the record's own fields, quoting them:
   - the action checked (`inputs`) and the client profile;
   - the verdict, and the rules in `regulations_cited`;
   - the derivation: which facts made each rule fire;
   - for carveout records, the verbatim provisions and the `decision_id`;
   - whether two engines ran and agreed (`engines_consistent`).
4. **Summarise for a compliance team** as a table: proof id, date, action, verdict, rules cited, replay result. Count only what you read; never estimate.
5. **State the limits**: a proof shows what the encoded rules say about the recorded facts. It does not show that the rules match the regulation or that the facts were right. Sample rules are illustrative and carveout packs are drafts with no legal review.

If a record does not reproduce, say so plainly first; do not rerun with different rules to make it match.
