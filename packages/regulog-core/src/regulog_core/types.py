"""Core data types: ``Fact``, ``Rule``, ``DatalogProof``, ``DerivationStep``.

These are the cross-engine interchange types. Every reasoning backend in the
regulog toolkit (`PythonDatalogBackend`, future Soufflé wrapper, future Squirrel
wrapper) consumes ``Fact``/``Rule`` and produces a ``DatalogProof`` whose
shape is defined here.

The Datalog dialect is intentionally minimal — Horn clauses with literal
unification, no negation, no comparison operators. Any threshold logic
(``< 0.10``, ``> 12 months``) is computed by callers as derived boolean
facts.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from enum import Enum
from typing import Any, Dict, List, Optional, Set, Tuple


@dataclass
class Fact:
    """A ground fact: ``predicate_name(arg1, arg2, ...)``.

    All arguments are strings. Numerics are stringified at fact-construction
    time so the inference engine can do straight literal unification.
    """

    predicate: str
    args: Tuple[str, ...]

    def __hash__(self) -> int:
        return hash((self.predicate, self.args))

    def __eq__(self, other: object) -> bool:
        if not isinstance(other, Fact):
            return NotImplemented
        return self.predicate == other.predicate and self.args == other.args

    def _format_atom(self) -> str:
        args_str = ", ".join(f'"{a}"' for a in self.args)
        return f"{self.predicate}({args_str})"

    def __repr__(self) -> str:
        return f"{self._format_atom()}."


@dataclass
class Rule:
    """A Horn clause: ``head :- body1, body2, ...``.

    Variables are uppercase first-letter strings (``"CLIENT"``); constants are
    lowercase (``"true"``). The matcher unifies variables against fact
    arguments and rejects substitutions that bind the same variable to
    different values across the body.

    ``source`` is the citation that follows a derived violation — typically
    the regulation ID that produced the rule.
    """

    head: Fact
    body: List[Fact]
    source: str = ""  # e.g. regulation ID

    def __repr__(self) -> str:
        if not self.body:
            return f"{self.head._format_atom()}."
        body_str = ", ".join(b._format_atom() for b in self.body)
        return f"{self.head._format_atom()} :- {body_str}."


@dataclass
class DerivationStep:
    """A single step in a Datalog derivation."""

    rule: str
    substitution: Dict[str, str]
    derived: str

    def to_dict(self) -> Dict[str, Any]:
        return {
            "rule": self.rule,
            "substitution": self.substitution,
            "derived": self.derived,
        }


@dataclass
class DatalogProof:
    """Result of Datalog execution.

    ``facts`` are the original ground facts; ``derived_facts`` are everything
    inferred. ``violations`` is the convenience subset of derived facts whose
    predicate begins with ``violation_`` (used by ``ComplianceVerifier``).
    ``derivation_steps`` is the ordered trace of rule firings — useful for
    audit and replay.
    """

    facts: Set[Fact] = field(default_factory=set)
    derived_facts: Set[Fact] = field(default_factory=set)
    violations: List[Dict[str, Any]] = field(default_factory=list)
    derivation_steps: List[Dict[str, Any]] = field(default_factory=list)

    def to_dict(self) -> Dict[str, Any]:
        return {
            "facts": [str(f) for f in self.facts],
            "derived_facts": [str(f) for f in self.derived_facts],
            "violations": self.violations,
            "derivation_steps": self.derivation_steps,
        }


class JurisdictionType(str, Enum):
    """Classification of a jurisdiction's regulatory style."""

    RULE_BASED = "rule_based"
    PRINCIPLE_BASED = "principle_based"
    OUTCOME_BASED = "outcome_based"


@dataclass
class ExemplarCluster:
    """A sub-concept cluster within a principle, scored via exemplar similarity."""

    cluster_id: str
    name: str
    positive_exemplars: List[str]
    negative_exemplars: List[str]
    weight: float = 1.0


@dataclass
class Principle:
    """A principle-based regulation that does not decompose into a Horn clause.

    Principles are assessed by semantic similarity between the input text and
    positive/negative exemplars organised into sub-concept clusters.
    """

    principle_id: str
    text: str
    jurisdiction: str
    jurisdiction_type: JurisdictionType
    clusters: List[ExemplarCluster]
    escalation_threshold: float = 0.6
    source: str = ""  # e.g. regulation ID


@dataclass
class ClusterAssessment:
    """Result of scoring one exemplar cluster against input text."""

    cluster_id: str
    name: str
    confidence_score: float  # 0.0 to 1.0
    avg_positive_sim: float
    avg_negative_sim: float
    exemplars_matched: int


@dataclass
class PrincipleAssessment:
    """Non-binary assessment result for a single principle."""

    principle_id: str
    principle_text: str
    confidence_score: float  # 0.0 to 1.0
    cluster_assessments: List[ClusterAssessment]
    escalation_required: bool
    human_review_reason: Optional[str] = None
    regulation_id: str = ""


__all__ = [
    "Fact",
    "Rule",
    "DerivationStep",
    "DatalogProof",
    "JurisdictionType",
    "ExemplarCluster",
    "Principle",
    "ClusterAssessment",
    "PrincipleAssessment",
]
