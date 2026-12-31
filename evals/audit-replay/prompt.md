---
description: Replaying a proof record to see whether the decision still holds should load regulog-audit and call replay_proof.
tags: [skill, audit]
timeout_seconds: 600
max_turns: 16
allowed_tools: [Read, Glob, Grep, Skill]
---

Does this proof record still hold under today's rules? Replay proof record REGULOG-20261217-103126-507650fb and tell me what changed.
