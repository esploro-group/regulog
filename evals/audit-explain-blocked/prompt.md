---
description: Explaining a past blocked decision from its proof record should load regulog-audit.
tags: [skill, audit]
timeout_seconds: 600
max_turns: 16
allowed_tools: [Read, Glob, Grep, Skill]
---

An agent's promotion was blocked last week and I need to explain the decision to our compliance officer. The proof record is:

{"proof_id": "REGULOG-20261217-103126-507650fb", "verdict": "blocked", "compliant": false, "engines_run": ["datalog", "audit-checklist"], "engines_consistent": true, "regulations_cited": ["FCA-COBS-4.12A/no-incentives", "FCA-COBS-4.12A/risk-warning"], "inputs": {"pack": "crypto-promotions", "text": "Bitcoin is up 40% this year. Open an account today and get a £50 bonus when you buy your first £100 of BTC!"}}

Why was this blocked, in plain words?
