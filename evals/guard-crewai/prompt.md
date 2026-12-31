---
description: A CrewAI agent's Python function that must be blocked on a rule should load regulog-guard-agent.
tags: [skill, guard]
timeout_seconds: 600
max_turns: 24
allowed_tools: [Read, Glob, Grep, Skill]
---

Quick question: my CrewAI agent calls a plain Python function place_order(product, amount). Which class wraps that function so a compliance rule can block the call before it runs?
