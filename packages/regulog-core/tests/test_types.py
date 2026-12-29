"""Tests for core type primitives."""

from __future__ import annotations

from regulog_core.types import DatalogProof, DerivationStep, Fact, Rule


class TestFact:
    def test_equality_and_hash(self):
        a = Fact("p", ("x", "y"))
        b = Fact("p", ("x", "y"))
        c = Fact("p", ("x", "z"))
        assert a == b
        assert hash(a) == hash(b)
        assert a != c

    def test_repr_round_trips(self):
        f = Fact("client_profile", ("3", "50000", "35", "medium", "retail"))
        assert "client_profile" in repr(f)
        assert "retail" in repr(f)
        assert repr(f) == 'client_profile("3", "50000", "35", "medium", "retail").'


class TestRule:
    def test_repr(self):
        rule = Rule(
            head=Fact("violation", ("CLIENT",)),
            body=[Fact("is_high_risk", ("true",))],
            source="COBS_22_6_2R",
        )
        assert repr(rule) == 'violation("CLIENT") :- is_high_risk("true").'

    def test_repr_multiple_body_atoms_has_single_trailing_stop(self):
        rule = Rule(
            head=Fact("violation_crypto", ("CLIENT",)),
            body=[Fact("is_high_risk", ("true",)), Fact("is_retail", ("true",))],
        )
        assert (
            str(rule)
            == 'violation_crypto("CLIENT") :- is_high_risk("true"), is_retail("true").'
        )

    def test_repr_empty_body_has_single_trailing_stop(self):
        rule = Rule(head=Fact("foo", ()), body=[])
        assert str(rule) == "foo()."

    def test_source_is_optional(self):
        rule = Rule(head=Fact("foo", ()), body=[])
        assert rule.source == ""


class TestDatalogProof:
    def test_to_dict_serialises(self):
        proof = DatalogProof(
            facts={Fact("a", ())},
            derived_facts={Fact("b", ())},
            violations=[{"predicate": "violation_x", "args": [], "message": "..."}],
            derivation_steps=[],
        )
        d = proof.to_dict()
        assert "facts" in d and "derived_facts" in d
        assert d["violations"][0]["predicate"] == "violation_x"


class TestDerivationStep:
    def test_to_dict(self):
        step = DerivationStep(
            rule="violation(C) :- is_high_risk(true).",
            substitution={"C": "CLIENT"},
            derived="violation(CLIENT).",
        )
        d = step.to_dict()
        assert d["rule"].startswith("violation(C)")
        assert d["substitution"] == {"C": "CLIENT"}
