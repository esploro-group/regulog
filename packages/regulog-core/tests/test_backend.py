"""Tests for ``PythonDatalogBackend``."""

from __future__ import annotations

import pytest

from regulog_core.backend import PythonDatalogBackend
from regulog_core.types import Fact, Rule


class TestForwardChaining:
    def test_simple_violation(self):
        backend = PythonDatalogBackend()
        backend.add_fact(Fact("is_high_risk", ("true",)))
        backend.add_fact(Fact("is_retail", ("true",)))
        backend.add_rule(
            Rule(
                head=Fact("violation_crypto", ("CLIENT",)),
                body=[Fact("is_high_risk", ("true",)), Fact("is_retail", ("true",))],
            )
        )
        proof = backend.run()
        assert any(v["predicate"] == "violation_crypto" for v in proof.violations)

    def test_no_violation_when_body_unsatisfied(self):
        backend = PythonDatalogBackend()
        backend.add_fact(Fact("is_high_risk", ("false",)))
        backend.add_rule(
            Rule(
                head=Fact("violation_crypto", ("CLIENT",)),
                body=[Fact("is_high_risk", ("true",))],
            )
        )
        proof = backend.run()
        assert proof.violations == []

    def test_unification_across_body_atoms(self):
        backend = PythonDatalogBackend()
        backend.add_fact(Fact("parent", ("alice", "bob")))
        backend.add_fact(Fact("parent", ("bob", "carol")))
        backend.add_rule(
            Rule(
                head=Fact("grandparent", ("X", "Z")),
                body=[Fact("parent", ("X", "Y")), Fact("parent", ("Y", "Z"))],
            )
        )
        proof = backend.run()
        derived = {(f.predicate, f.args) for f in proof.derived_facts}
        assert ("grandparent", ("alice", "carol")) in derived

    def test_iteration_cap_bounds_runaway(self):
        backend = PythonDatalogBackend()
        backend.max_iterations = 3
        # Self-recursive rule with infinite domain
        backend.add_fact(Fact("nat", ("0",)))
        backend.add_rule(
            Rule(
                head=Fact("nat", ("X",)),
                body=[Fact("nat", ("X",))],
            )
        )
        proof = backend.run()
        # Should terminate by hitting the cap, not run forever
        assert len(proof.facts) >= 1


class TestParser:
    def test_parse_facts_and_rules(self):
        backend = PythonDatalogBackend()
        backend.parse(
            """
            % cooling-off violations
            is_high_risk(true).
            is_retail(true).
            violation_crypto(CLIENT) :- is_high_risk(true), is_retail(true).
            """
        )
        proof = backend.run()
        assert any(v["predicate"] == "violation_crypto" for v in proof.violations)

    def test_parse_rejects_invalid_atom(self):
        backend = PythonDatalogBackend()
        with pytest.raises(ValueError):
            backend.parse("not a valid atom")

    def test_parse_multi_argument_body_atoms(self):
        backend = PythonDatalogBackend()
        backend.parse(
            """
            holds(c1, wallet_a).
            restricted(wallet_a).
            violation_hold(Client, Asset) :- holds(Client, Asset), restricted(Asset).
            """
        )
        proof = backend.run()
        derived = {(f.predicate, f.args) for f in proof.derived_facts}
        assert ("violation_hold", ("c1", "wallet_a")) in derived
        assert any(v["predicate"] == "violation_hold" for v in proof.violations)

    def test_parse_multi_argument_body_atoms_with_quoted_comma(self):
        backend = PythonDatalogBackend()
        backend.parse(
            """
            note("a, b", ok).
            flag(X) :- note(X, ok).
            """
        )
        assert Fact("note", ("a, b", "ok")) in backend.facts
        assert len(backend.rules) == 1
        assert backend.rules[0].body == [Fact("note", ("X", "ok"))]
        proof = backend.run()
        assert ("flag", ("a, b",)) in {(f.predicate, f.args) for f in proof.derived_facts}

    @pytest.mark.parametrize(
        "program",
        [
            "p(X) :- a(X, b(Y).",
            "p(X) :- a(X), .",
            'p(X) :- a("unterminated).',
        ],
    )
    def test_parse_rejects_malformed_rule_body(self, program: str):
        backend = PythonDatalogBackend()
        with pytest.raises(ValueError):
            backend.parse(program)


class TestQuery:
    def test_query_returns_matching_facts(self):
        backend = PythonDatalogBackend()
        backend.add_fact(Fact("client", ("c1",)))
        backend.add_fact(Fact("client", ("c2",)))
        backend.add_fact(Fact("other", ("c3",)))
        backend.run()
        out = backend.query("client", "c1")
        assert len(out) == 1
        assert out[0].args == ("c1",)
