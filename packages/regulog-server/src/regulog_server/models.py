"""Pydantic request / response shapes for the HTTP surface.

These are the wire types the OpenAPI schema is generated from. Every endpoint
in :mod:`regulog_server.routes` references a model from this file — there is
intentionally no ad-hoc dict-shaped payload anywhere in the request path so
clients can codegen against ``/openapi.json``.

The shapes mirror :class:`regulog_core.ClientProfile` and
:class:`regulog_core.ComplianceResult` rather than re-exporting them — a
deliberate choice so the wire contract can evolve independently of the kernel
dataclasses (e.g. adding fields, accepting both string and integer enum
values).
"""

from __future__ import annotations

from typing import Any, Dict, List, Literal, Optional

from pydantic import BaseModel, ConfigDict, Field, model_validator


# ---------------------------------------------------------------------------
# Verification request / response
# ---------------------------------------------------------------------------


class ClientProfileModel(BaseModel):
    """Wire shape for :class:`regulog_core.ClientProfile`.

    Every field is optional. A field left out takes the core default and is
    reported in the verdict's ``profile_defaults``; a rule that depends on a
    defaulted field escalates instead of releasing (issue #52).
    """

    model_config = ConfigDict(extra="forbid")

    knowledge_score: Optional[int] = Field(default=None, ge=1, le=5)
    liquid_assets: Optional[int] = Field(default=None, ge=0)
    age: Optional[int] = Field(default=None, ge=0, le=130)
    risk_tolerance: Optional[Literal["low", "medium", "high"]] = Field(default=None)
    is_retail: Optional[bool] = Field(default=None)


class RegulationModel(BaseModel):
    """Inline regulation payload accepted by ``/v1/verify``.

    Either ``id`` + ``text`` is sufficient; everything else is metadata that
    flows through unchanged into ``regulations_cited`` / proof records.
    """

    model_config = ConfigDict(extra="allow")

    id: str
    text: str


class VerifyRequest(BaseModel):
    """The request body for ``POST /v1/verify``."""

    model_config = ConfigDict(extra="forbid")

    scenario: str = Field(..., min_length=1)
    client_profile: ClientProfileModel
    rules_pack: Optional[str] = Field(
        default=None,
        description=(
            "Identifier of an installed rule pack (e.g. 'example/my-pack'), or a "
            "backend pack such as 'carveout:uk-financial-promotion'. "
            "Either rules_pack or rules must be supplied; supplying both is allowed "
            "but the inline 'rules' list takes precedence."
        ),
    )
    facts: Optional[Dict[str, Any]] = Field(
        default=None,
        description=(
            "Structured facts for a fact-based backend pack (carveout:<pack-id>), flat "
            "('comm.form': ...) or nested. The most reliable route: recorded as supplied. "
            "null or a missing fact means unknown."
        ),
    )
    require_approved: bool = Field(
        default=True,
        description=(
            "carveout packs: count only approved rules (carveout's default; today's draft "
            "packs then escalate). false shows what the draft rules say."
        ),
    )
    rules: Optional[List[RegulationModel]] = Field(
        default=None,
        description="Inline list of regulations to evaluate against.",
    )
    domain: str = Field(default="financial_services")
    top_k: int = Field(default=5, ge=1, le=100)
    persist: Optional[bool] = Field(
        default=None,
        description=(
            "If unset, falls back to settings.persist_proofs. If true, the verdict "
            "and inputs are written to the configured proof store."
        ),
    )

    @model_validator(mode="after")
    def _require_rules(self) -> "VerifyRequest":
        # A request with nothing to check must be an error, not a green light
        # (issue #2). An empty inline list counts as "no rules".
        if not self.rules and not self.rules_pack:
            raise ValueError(
                "supply 'rules' (a non-empty list) or 'rules_pack'; "
                "a verification with no rules cannot be compliant"
            )
        return self


class VerifyResponse(BaseModel):
    """The response shape for ``POST /v1/verify``."""

    model_config = ConfigDict(extra="forbid")

    proof_id: str
    verdict: str = Field(
        default="",
        description="released | blocked | escalated | refused. Act only on 'released'.",
    )
    compliant: bool
    violations: List[Dict[str, Any]] = Field(
        default_factory=list,
        description="Each violation names the regulations behind it in 'regulation_ids'.",
    )
    regulations_cited: List[str] = Field(
        default_factory=list,
        description="Regulations whose rule fired (not every rule considered).",
    )
    regulations_considered: List[str] = Field(default_factory=list)
    regulations_retrieved: List[str] = Field(default_factory=list)
    escalation_required: bool = False
    escalation_reasons: List[str] = Field(default_factory=list)
    derivation_steps: List[Dict[str, Any]] = Field(default_factory=list)
    engines_run: List[str] = Field(default_factory=list)
    engines_consistent: Optional[bool] = Field(
        default=None,
        description="Whether independent engines agreed; null when only one engine ran.",
    )
    verification_time_ms: int = 0
    profile_defaults: List[str] = Field(
        default_factory=list,
        description="Client-profile fields that were not supplied and took a default.",
    )
    carveout: Optional[Dict[str, Any]] = Field(
        default=None,
        description=(
            "Present when a carveout pack decided: the carveout decision record and "
            "decision_id, pack digest, facts (supplied, extracted, unknown) and the cited "
            "provisions with their verbatim text."
        ),
    )


# ---------------------------------------------------------------------------
# Batch
# ---------------------------------------------------------------------------


class BatchVerifyRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    requests: List[VerifyRequest]


class BatchVerifyResponse(BaseModel):
    model_config = ConfigDict(extra="forbid")

    results: List[VerifyResponse]


# ---------------------------------------------------------------------------
# Proofs
# ---------------------------------------------------------------------------


class ProofResponse(BaseModel):
    """Persisted proof record returned by ``GET /v1/proofs/{id}``.

    The shape is deliberately permissive — the underlying record was produced
    by :func:`regulog_core.make_proof_record` and may evolve between regulog
    versions. We expose the full record verbatim under ``record`` and pull a
    few addressable fields up to the top level for convenience.
    """

    model_config = ConfigDict(extra="forbid")

    proof_id: str
    record: Dict[str, Any]


class ProofList(BaseModel):
    """Summaries of stored proof records, newest first."""

    model_config = ConfigDict(extra="forbid")

    proofs: List[Dict[str, Any]] = Field(default_factory=list)


class ReplayResponse(BaseModel):
    """Result of ``POST /v1/proofs/{id}/replay``."""

    model_config = ConfigDict(extra="forbid")

    digests_match: bool
    verdict_matches: bool
    recomputed: VerifyResponse
    decision_id_matches: Optional[bool] = Field(
        default=None,
        description="carveout-backed proofs: re-running carveout gave the same decision_id.",
    )


# ---------------------------------------------------------------------------
# Rule packs / regimes
# ---------------------------------------------------------------------------


class RulePackSummary(BaseModel):
    model_config = ConfigDict(extra="forbid")

    id: str
    version: str = "unknown"
    rules_count: int = 0


class RulePacksList(BaseModel):
    model_config = ConfigDict(extra="forbid")

    packs: List[RulePackSummary] = Field(default_factory=list)


class RulePackDetail(BaseModel):
    """The first 50 rules of a pack, plus a count of the total."""

    model_config = ConfigDict(extra="forbid")

    id: str
    version: str = "unknown"
    rules_count: int = 0
    total: int = 0
    rules: List[Dict[str, Any]] = Field(default_factory=list)
    metadata: Dict[str, Any] = Field(default_factory=dict)


class RegimeSummary(BaseModel):
    model_config = ConfigDict(extra="forbid")

    jurisdiction: str
    pack_id: str
    rules_count: int = 0
    authorities: List[str] = Field(default_factory=list)


class RegimesList(BaseModel):
    model_config = ConfigDict(extra="forbid")

    regimes: List[RegimeSummary] = Field(default_factory=list)


# ---------------------------------------------------------------------------
# Health
# ---------------------------------------------------------------------------


class HealthStatus(BaseModel):
    model_config = ConfigDict(extra="forbid")

    status: str
    checks: Dict[str, str] = Field(default_factory=dict)


__all__ = [
    "ClientProfileModel",
    "RegulationModel",
    "VerifyRequest",
    "VerifyResponse",
    "BatchVerifyRequest",
    "BatchVerifyResponse",
    "ProofResponse",
    "ProofList",
    "ReplayResponse",
    "RulePackSummary",
    "RulePacksList",
    "RulePackDetail",
    "RegimeSummary",
    "RegimesList",
    "HealthStatus",
]
