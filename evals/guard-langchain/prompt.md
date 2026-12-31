---
description: Putting a compliance gate in front of a LangChain agent's tool should load regulog-guard-agent.
tags: [skill, guard]
timeout_seconds: 600
max_turns: 24
allowed_tools: [Read, Glob, Grep, Skill]
---

Quick question: which class wraps my LangChain agent's send_payment tool so a compliance rule can block the call before it runs?
