"""Pure-Python forward-chaining Datalog engine.

A minimal Horn-clause evaluator: literal unification, no negation, no
comparison operators, no aggregation. The backend exists to give the
verification kernel a deterministic in-process reasoner that requires no
external binary (Soufflé) or VM (Squirrel).

The same ``Fact`` / ``Rule`` interface is the contract every reasoning
backend in the regulog toolkit honours, so consumers can swap this for a
production engine without touching the rest of the call site.
"""

from __future__ import annotations

import logging
import re
from typing import Any, Dict, List, Optional, Set, Tuple

from regulog_core.types import DatalogProof, Fact, Rule

logger = logging.getLogger(__name__)


class PythonDatalogBackend:
    """Pure-Python forward-chaining Datalog engine.

    Usage::

        backend = PythonDatalogBackend()
        backend.add_fact(Fact("is_high_risk", ("true",)))
        backend.add_rule(Rule(
            head=Fact("violation_crypto", ("CLIENT",)),
            body=[Fact("is_high_risk", ("true",))],
        ))
        proof = backend.run()
    """

    def __init__(self) -> None:
        self.facts: Set[Fact] = set()
        self.rules: List[Rule] = []
        self.max_iterations = 1000

    # ------------------------------------------------------------------
    # Inputs
    # ------------------------------------------------------------------
    def add_fact(self, fact: Fact) -> None:
        """Add a ground fact."""
        self.facts.add(fact)

    def add_facts(self, facts: List[Fact]) -> None:
        """Add multiple ground facts."""
        for f in facts:
            self.facts.add(f)

    def add_rule(self, rule: Rule) -> None:
        """Add a Horn clause."""
        self.rules.append(rule)

    def parse(self, program: str) -> None:
        """Parse a simple Datalog program string. One statement per line.

        Lines starting with ``%`` are comments. Lines containing ``:-`` are
        Horn clauses; otherwise they are facts. Trailing periods are
        optional.
        """
        for line in program.splitlines():
            stripped = line.strip()
            if not stripped or stripped.startswith("%"):
                continue
            self._parse_line(stripped)

    @staticmethod
    def _split_top_level(text: str, *, allow_empty: bool = False) -> List[str]:
        """Split ``text`` on commas at parenthesis depth zero outside quotes."""
        stripped = text.strip()
        if not stripped:
            if allow_empty:
                return []
            raise ValueError(f"Empty atom in rule body: {text}")

        parts: List[str] = []
        current: List[str] = []
        depth = 0
        quote: Optional[str] = None
        escaped = False

        for ch in stripped:
            if escaped:
                current.append(ch)
                escaped = False
                continue
            if quote is not None:
                current.append(ch)
                if ch == "\\":
                    escaped = True
                elif ch == quote:
                    quote = None
                continue
            if ch in ("'", '"'):
                quote = ch
                current.append(ch)
            elif ch == "(":
                depth += 1
                current.append(ch)
            elif ch == ")":
                depth -= 1
                if depth < 0:
                    raise ValueError(f"Unbalanced parentheses in: {text}")
                current.append(ch)
            elif ch == "," and depth == 0:
                part = "".join(current).strip()
                if not part:
                    raise ValueError(f"Empty item in: {text}")
                parts.append(part)
                current = []
            else:
                current.append(ch)

        if quote is not None:
            raise ValueError(f"Unterminated string in: {text}")
        if depth != 0:
            raise ValueError(f"Unbalanced parentheses in: {text}")
        tail = "".join(current).strip()
        if not tail:
            raise ValueError(f"Empty item in: {text}")
        parts.append(tail)
        return parts

    def _parse_line(self, line: str) -> None:
        if line.endswith("."):
            line = line[:-1]
        if ":-" in line:
            head_str, body_str = line.split(":-", 1)
            head = self._parse_atom(head_str.strip())
            body_atoms = [self._parse_atom(a) for a in self._split_top_level(body_str)]
            self.add_rule(Rule(head=head, body=body_atoms))
        else:
            self.add_fact(self._parse_atom(line))

    @classmethod
    def _parse_atom(cls, atom_str: str) -> Fact:
        """Parse ``predicate(args)`` into a ``Fact``."""
        match = re.match(r"(\w+)\s*\(([^)]*)\)", atom_str)
        if not match:
            raise ValueError(f"Invalid atom: {atom_str}")
        predicate = match.group(1)
        args_raw = cls._split_top_level(match.group(2), allow_empty=True)
        args = tuple(a.strip().strip("\"'") for a in args_raw if a.strip())
        return Fact(predicate=predicate, args=args)

    # ------------------------------------------------------------------
    # Inference
    # ------------------------------------------------------------------
    def run(self) -> DatalogProof:
        """Run forward-chaining inference until fixpoint or iteration cap."""
        derived = set(self.facts)
        proof = DatalogProof(facts=set(self.facts))

        iteration = 0
        while iteration < self.max_iterations:
            new_facts: Set[Fact] = set()
            for rule in self.rules:
                substitutions = self._match_rule(rule, derived)
                for subst in substitutions:
                    new_fact = self._substitute(rule.head, subst)
                    if new_fact not in derived:
                        new_facts.add(new_fact)
                        proof.derivation_steps.append(
                            {
                                "rule": str(rule),
                                "substitution": subst,
                                "derived": str(new_fact),
                            }
                        )

            if not new_facts:
                break

            derived.update(new_facts)
            iteration += 1

        proof.derived_facts = derived - self.facts
        proof.violations = self._extract_violations(derived)
        return proof

    def _match_rule(self, rule: Rule, facts: Set[Fact]) -> List[Dict[str, str]]:
        """Find all substitutions that make the rule body true."""
        if not rule.body:
            return [{}]

        substitutions: List[Dict[str, str]] = [{}]
        for atom in rule.body:
            new_subs: List[Dict[str, str]] = []
            for subst in substitutions:
                for fact in facts:
                    if fact.predicate != atom.predicate:
                        continue
                    if len(fact.args) != len(atom.args):
                        continue
                    merged = self._merge_substitution(subst, atom.args, fact.args)
                    if merged is not None:
                        new_subs.append(merged)
            substitutions = new_subs
            if not substitutions:
                break
        return substitutions

    @staticmethod
    def _merge_substitution(
        subst: Dict[str, str],
        atom_args: Tuple[str, ...],
        fact_args: Tuple[str, ...],
    ) -> Optional[Dict[str, str]]:
        """Try to unify atom args with fact args under the current substitution."""
        result = dict(subst)
        for a, f in zip(atom_args, fact_args):
            if a and a[0].isupper():
                if a in result:
                    if result[a] != f:
                        return None
                else:
                    result[a] = f
            else:
                if a != f:
                    return None
        return result

    @staticmethod
    def _substitute(fact: Fact, subst: Dict[str, str]) -> Fact:
        """Apply a substitution to a fact."""
        new_args = tuple(subst.get(a, a) for a in fact.args)
        return Fact(predicate=fact.predicate, args=new_args)

    @staticmethod
    def _extract_violations(facts: Set[Fact]) -> List[Dict[str, Any]]:
        """Convenience: every derived fact whose predicate starts with ``violation``."""
        out: List[Dict[str, Any]] = []
        for f in facts:
            if f.predicate.lower().startswith("violation"):
                out.append(
                    {
                        "predicate": f.predicate,
                        "args": list(f.args),
                        "message": f"Violation: {f.predicate}({', '.join(f.args)})",
                    }
                )
        return out

    # ------------------------------------------------------------------
    # Queries
    # ------------------------------------------------------------------
    def query(self, predicate: str, *args: str) -> List[Fact]:
        """Query the union of original + derived facts.

        Lowercase args are constants and must match exactly; uppercase or
        empty positions are wildcards.
        """
        results: List[Fact] = []
        for f in self.facts | self.derived_facts:
            if f.predicate != predicate:
                continue
            if len(f.args) != len(args):
                continue
            match = True
            for a, f_arg in zip(args, f.args):
                if a and a[0].islower() and a != f_arg:
                    match = False
                    break
            if match:
                results.append(f)
        return results

    @property
    def derived_facts(self) -> Set[Fact]:
        """Derived facts from the last ``run()`` call."""
        return getattr(self, "_derived_facts", set())

    @derived_facts.setter
    def derived_facts(self, value: Set[Fact]) -> None:
        self._derived_facts = value


__all__ = ["PythonDatalogBackend"]
