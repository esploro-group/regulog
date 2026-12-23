# Architecture Overview

regulog is built around a single non-negotiable invariant: **every compliance verdict must be defensible without an LLM in the loop.** Every architectural decision flows from that.

This page is for engineers and architects evaluating regulog for production use. It maps the package into five layers, shows how a single verification request flows through them, and points to the source of truth for each abstraction so you can read the code, not just the docs.

---

## Layered architecture

```mermaid
graph TD
    subgraph L5["5 · Agent frameworks"]
        LC[LangChain] & LG[LangGraph] & CW[CrewAI] & AG[AutoGen] & PAI[PydanticAI] & CSDK[Claude Agent SDK]
    end
    subgraph L4["4 · Adapters (regulog.integrations)"]
        BT["BaseRegulogTool · FrameworkAdapter"]
    end
    subgraph L3["3 · Verification core"]
        CV["ComplianceVerifier"]
    end
    subgraph L2["2 · Pluggable components"]
        SR["ZVectorSearchTool"] & BE["PythonDatalogBackend"] & SQ["Squirrel runtime (optional)"]
    end
    subgraph L1["1 · Document pipeline (offline)"]
        SE["RegulogEngine · DocumentSetProcessor"]
        AGT["agents: extract → aggregate → resolve → synthesize"]
    end
    L5 --> L4 --> L3
    L3 --> SR
    L3 --> BE
    BE -.optional swap.-> SQ
    AGT -->|builds rule sets| BE
```

| # | Layer | Responsibility | Source |
| - | --- | --- | --- |
| 5 | **Agent frameworks** | Third-party runtimes — never imported into regulog, only adapted to. | external |
| 4 | **Adapters** | Translate between framework idioms (BaseTool, StateGraph node, MCP tool, AutoGen function) and the verification core. Stateless, swappable. | [`packages/regulog-integrations/src/regulog_integrations/`](https://github.com/esploro-group/regulog/tree/main/python/regulog/integrations) |
| 3 | **Verification core** | The single point at which a "scenario + profile + regulations" tuple becomes a `ComplianceResult`. The only layer with business logic about compliance. | [`compliance_verifier.py`](https://github.com/esploro-group/regulog/blob/main/packages/regulog-core/src/regulog_core/verifier.py) |
| 2 | **Pluggable components** | Retrieval and reasoning, both swappable. The default Python implementations require no external services; production deployments can swap in `zvec` indexes and Soufflé/Squirrel. | [`tools/`](https://github.com/esploro-group/regulog/tree/main/python/regulog/tools), [`backends/`](https://github.com/esploro-group/regulog/tree/main/python/regulog/backends) |
| 1 | **Document pipeline** | Offline: turns regulatory PDFs into the rule sets that layer 2 consumes. Multi-agent, conflict-aware. | [`agents/`](https://github.com/esploro-group/regulog/tree/main/python/regulog/agents), [`core.py`](https://github.com/esploro-group/regulog/blob/main/python/regulog/core.py) |

Three observations matter for an architecture review:

- **Layer 3 is what you trust.** The verification core has no LLM dependency, no external service, and is fully unit-testable. Adapters can do anything they like as long as they hand a `(scenario, ClientProfile, regulations)` tuple to layer 3 and return its `ComplianceResult`.
- **Layer 1 is decoupled from the rest.** You can use regulog entirely without the document pipeline by curating rule sets yourself and feeding them to `ComplianceVerifier`. The document pipeline is a convenience for organisations whose regulations live in PDFs, not a runtime dependency of verification.
- **Layer 2 is where backend choices live.** The default `PythonDatalogBackend` is sufficient for development and small production loads. Soufflé and the Squirrel runtime drop in as alternative backends when you need the dual-engine consensus check (see [Dual-Engine Design](dual-engine.md)).

---

## Request flow: one verification

```mermaid
sequenceDiagram
    participant App as App / Agent
    participant Adapter as regulog.integrations.<framework>
    participant Verifier as ComplianceVerifier
    participant Search as ZVectorSearchTool
    participant Backend as PythonDatalogBackend

    App->>Adapter: scenario + client_profile
    Adapter->>Verifier: verify(scenario, ClientProfile)
    Verifier->>Search: search(scenario, top_k=5, domain="financial_services")
    Search-->>Verifier: List[RegulationResult]
    Verifier->>Backend: add_fact(...) × N
    Verifier->>Backend: add_rule(...) × N (per regulation)
    Verifier->>Backend: run()
    Backend-->>Verifier: DatalogProof (facts, derived_facts, violations)
    Verifier-->>Adapter: ComplianceResult (compliant, violations, regulations_cited, proof_id)
    Adapter-->>App: framework-shaped response
```

The whole path is synchronous logic over async I/O. No LLM call is made in this loop — *the LLM, if present, is upstream (in the agent's reasoning) or downstream (in the response generation), but never in the verification path itself.* That is what makes the verdict reproducible.

### Where time goes

For a typical FCA-domain verification with 5 retrieved regulations:

| Phase | Typical | Notes |
| --- | --- | --- |
| `Search.search` (zvec or fallback) | 1–3 ms | Embedding lookup or keyword scan over loaded regs. |
| `Verifier._extract_investment_info` | <0.5 ms | Regex + keyword map. |
| `Backend.add_fact` × N + `add_rule` × N | <0.5 ms | Pure Python, no I/O. |
| `Backend.run()` (forward chaining) | 1–2 ms | Bounded by 1000 iterations; usually converges in <10. |
| **Total** | **3–6 ms** | Verified continuously by `tests/integration/`. |

Document processing is a different story (~10–20 s/PDF, dominated by extraction) and runs offline — it is never on the verification critical path.

---

## What's in the verification core

The verification core fits in roughly 200 lines of Python. Its public surface is intentionally small:

| Symbol | What it is | Source |
| --- | --- | --- |
| `ComplianceVerifier.verify(scenario, client_profile, *, domain, top_k, regulations)` | The only entry point. Returns a `ComplianceResult`. | `verification/compliance_verifier.py` |
| `ClientProfile(knowledge_score, liquid_assets, age, risk_tolerance, is_retail)` | Pydantic-friendly dataclass; the only profile shape regulog understands. | same file |
| `ComplianceResult(compliant, violations, regulations_cited, proof_id, engines_consistent, verification_time_ms)` | Verdict + evidence. `proof_id` is stable for a given input set. | same file |

Everything else — predicate signatures, two-level search, the agent pipeline — exists to *feed* this entry point. None of it is required for verification to run.

### What `ComplianceVerifier.verify` actually does

1. **Retrieve** regulations relevant to the scenario (skipped if `regulations=` is provided directly).
2. **Build facts** from `ClientProfile` and a regex-based extraction of product/amount from the scenario string.
3. **Build rules** by inspecting each retrieved regulation's text for trigger phrases (e.g. *"suitability"* + *"knowledge"*, *"crypto"*) and emitting matching Horn clauses.
4. **Run forward-chaining** until fixpoint or the 1000-iteration cap.
5. **Extract violations** — every derived fact whose predicate begins with `violation_` is a violation, with regulation IDs from step 1 attached as citations.

Step 3 is the only place the verifier is opinionated about *which* regulations matter. It is intentionally simple and string-driven so that the rule set is auditable; production deployments author rule templates explicitly and swap step 3 for a deterministic mapping (see [Extending regulog](extending-regulog.md)).

---

## Why this shape, not another?

Three rejected alternatives, for the architect doing due diligence:

| Alternative | Why we did not choose it |
| --- | --- |
| **A single LLM call that "reasons about" the regulation** | Output is a probability, not a proof. Regulators do not accept probabilistic defence; the whole project exists to fix that. |
| **A single classical Datalog solver (Soufflé only)** | Operationally heavy (external binary, JIT compilation per query) and lacks an audit-trail format business teams can read. The Squirrel companion engine exists precisely to bridge that gap. |
| **A graph database (Neo4j, etc.) with Cypher rules** | Expressive enough, but the dual-engine consensus check (see [Dual-Engine Design](dual-engine.md)) needs two semantically distinct evaluators. A second graph DB is not semantically distinct. |

---

## Where to read next

- [Dual-Engine Design](dual-engine.md) — the consensus rule and what proof equivalence means.
- [Predicate-Signature Index](predicate-signature-index.md) — how the two-level search keeps retrieval both precise and recall-complete.
- [Extending regulog](extending-regulog.md) — adding a framework adapter, swapping the backend, or plugging in a new LLM.
- [User Guide → Compliance Verification](../user-guide/compliance-verification.md) — the same flow from a user's perspective rather than an architect's.
