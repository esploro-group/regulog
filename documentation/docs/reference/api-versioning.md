# API versioning

What clients of the `regulog-server` HTTP API can rely on, and how the API changes.

The spec is committed at
[`packages/regulog-server/openapi.json`](https://github.com/esploro-group/regulog/blob/main/packages/regulog-server/openapi.json).
A running server also serves its own spec at `/openapi.json`.

regulog is experimental. This page describes how the shape of the API changes. It says
nothing about verdicts: a new rule pack or a fix to an engine can change the verdict for
the same request without changing the API.

---

## What v1 guarantees

For every path in the committed spec, these changes do not happen without the
[deprecation period](#deprecation) below:

- a path, method or success status code is removed
- a response field is removed or renamed, or its type changes
- a request field is removed or renamed, or accepts fewer values than before
- a new required request field is added

These changes can happen in any release:

- a new path
- a new optional request field
- a new response field
- a new or reworded description

**Ignore response fields you do not know.** A client that rejects unknown fields can break
on a change that this policy allows.

### What is not covered

- `/v1/samples/*`, which serves the local web UI. It is off by default and not in the
  committed spec.
- The metric names and labels in `/v1/metrics`.
- The contents of fields the spec types as a free-form object: `violations`,
  `derivation_steps`, `carveout`, `record`, `proofs`, and a rule pack's `rules` and
  `metadata`. The field itself is covered, but the keys inside it are not.
- The wording of error messages in `detail`.

---

## Deprecation

A field or endpoint that is going away is first marked `deprecated` in the spec, with an
entry in the `regulog-server` changelog that names the replacement. It keeps working for
at least **6 months and two minor releases**, whichever is longer.

A security fix, or a fix for a verdict that wrongly said `released`, can be made sooner.
The changelog entry then says so.

---

## How v2 would be introduced

There is no v2 planned. A change that cannot be made by adding to v1 would go into v2:

1. v2 is served under `/v2`, next to `/v1`, by the same server.
2. The changelog and this page list each difference and how to move to it.
3. `/v1` is marked deprecated when v2 is released, and keeps working for at least the
   deprecation period.

---

## How this is checked

- A test fails when `openapi.json` does not match the server.
- CI compares the spec with the base branch using
  [oasdiff](https://github.com/oasdiff/oasdiff), and fails on a breaking change unless the
  pull request has the `breaking-change` label.

oasdiff compares the two specs only. It cannot see a change in behaviour that leaves the
spec the same, such as a verdict string with a new meaning, because `verdict` is a plain
string in the spec. Reviewers check for those.
