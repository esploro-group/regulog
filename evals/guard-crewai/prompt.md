---
description: A CrewAI agent's Python function that must be blocked on a rule should load regulog-guard-agent.
tags: [skill, guard]
timeout_seconds: 600
max_turns: 24
allowed_tools: [Read, Glob, Grep, Skill]
---

My CrewAI agent calls a plain Python function place_order(product, amount). I want that call stopped when a compliance rule says no, and a record of why. How do I add that?
