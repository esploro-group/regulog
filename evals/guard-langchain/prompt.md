---
description: Putting a compliance gate in front of a LangChain agent's tool should load regulog-guard-agent.
tags: [skill, guard]
timeout_seconds: 600
max_turns: 16
allowed_tools: [Read, Glob, Grep, Skill]
---

How do I put a compliance gate in front of my LangChain agent's send_payment tool so it is blocked when a rule says no, with an audit record of why?
