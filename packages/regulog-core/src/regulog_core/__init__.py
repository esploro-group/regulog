"""regulog verification kernel — pure-Python, no ML deps.

The embedding-friendly heart of the regulog toolkit. Sub-modules:

    regulog_core.types        Fact, Rule, DatalogProof, DerivationStep
    regulog_core.backend      PythonDatalogBackend
    regulog_core.verifier     ComplianceVerifier
    regulog_core.profile      ClientProfile, ComplianceResult
    regulog_core.provenance   rule-pack hashing, proof persistence, replay
    regulog_core._registry    entry-point discovery for installed rule packs

Most consumers can do::

    from regulog_core import ComplianceVerifier, ClientProfile, PythonDatalogBackend

The legacy ``from regulog import …`` paths in the parent ``regulog`` distribution
re-export from here through phases 1–4 of the v1.0 modular rollout, then
disappear.
"""

from __future__ import annotations

__version__ = "0.3.0"

from regulog_core.types import (
    ClusterAssessment,
    DatalogProof,
    DerivationStep,
    ExemplarCluster,
    Fact,
    JurisdictionType,
    Principle,
    PrincipleAssessment,
    Rule,
)
from regulog_core.backend import PythonDatalogBackend
from regulog_core.verifier import ComplianceVerifier
from regulog_core.profile import ClientProfile, ComplianceResult
from regulog_core.jurisdiction import JurisdictionProfile
from regulog_core.provenance import (
    content_hash_rule_pack,
    make_proof_record,
    write_proof,
    read_proof,
    record_sha256,
    verify_record,
    verify_chain,
)
from regulog_core._registry import (
    RulePackUnavailable,
    discover_rule_pack_backends,
    discover_rule_packs,
    get_rule_pack,
)

__all__ = [
    "__version__",
    # types
    "Fact",
    "Rule",
    "DatalogProof",
    "DerivationStep",
    "JurisdictionType",
    "ExemplarCluster",
    "Principle",
    "ClusterAssessment",
    "PrincipleAssessment",
    # backend
    "PythonDatalogBackend",
    # verifier
    "ComplianceVerifier",
    "ClientProfile",
    "ComplianceResult",
    "JurisdictionProfile",
    # provenance
    "content_hash_rule_pack",
    "make_proof_record",
    "write_proof",
    "read_proof",
    "record_sha256",
    "verify_record",
    "verify_chain",
    # registry
    "discover_rule_packs",
    "discover_rule_pack_backends",
    "get_rule_pack",
    "RulePackUnavailable",
]
