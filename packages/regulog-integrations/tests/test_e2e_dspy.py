"""Offline DSPy recorder tests: a scripted DummyLM and stub tools, no network."""

import json

import pytest

dspy = pytest.importorskip("dspy")

from dspy.utils import DummyLM

from regulog_core.provenance import verify_chain
from regulog_integrations.base import ComplianceGate
from regulog_integrations.dspy import RegulogDSPyCallback, guard_tool


@pytest.fixture
def gate(regulations, e2e):
    return ComplianceGate(regulations=regulations, client_profile=e2e.NOVICE)


def read_proofs(proof_dir):
    return [json.loads(p.read_text()) for p in sorted(proof_dir.glob("*.json"))]


def test_one_record_per_tool_call_and_the_chain_verifies(tmp_path):
    callback = RegulogDSPyCallback(proof_dir=tmp_path)
    tool = dspy.Tool(lambda product, amount: "placed", name="place_order")

    with dspy.context(callbacks=[callback]):
        result = tool(product="Bitcoin", amount=50000)

    assert result == "placed"
    assert len(callback.records) == 1
    (record,) = callback.records
    assert record["verdict"]["kind"] == "tool_call"
    assert record["verdict"]["outcome"] == "ok"
    assert record["verdict"]["exception_class"] is None
    assert record["inputs"]["tool"] == "place_order"
    assert record["inputs"]["arguments_canonical_form"] == "sha256/json-sorted-compact-utf8/v1"
    assert isinstance(record["inputs"]["call_id"], str) and record["inputs"]["call_id"]
    # The arguments themselves stay out of the record.
    assert "Bitcoin" not in json.dumps(record)
    (path,) = tmp_path.glob("*.json")
    assert json.loads(path.read_text()) == record
    # The written folder is a verifiable hash chain.
    assert verify_chain(read_proofs(tmp_path))["status"] == "valid"


def test_tool_exception_recorded_with_outcome_error():
    callback = RegulogDSPyCallback()
    tool = dspy.Tool(
        lambda product, amount: (_ for _ in ()).throw(ValueError("boom")), name="place_order"
    )

    with dspy.context(callbacks=[callback]):
        with pytest.raises(ValueError):
            tool(product="Bitcoin", amount=50000)

    assert len(callback.records) == 1
    (record,) = callback.records
    assert record["verdict"]["kind"] == "tool_call"
    assert record["verdict"]["outcome"] == "error"
    assert record["verdict"]["exception_class"] == "ValueError"
    assert "boom" not in json.dumps(record)


def test_lm_text_absent_by_default_and_present_with_the_flag():
    predictor = dspy.Predict("question -> answer")

    callback = RegulogDSPyCallback()
    with dspy.context(lm=DummyLM([{"answer": "red"}]), callbacks=[callback]):
        predictor(question="What color is the sky?")

    assert len(callback.records) == 1
    (record,) = callback.records
    assert record["verdict"]["kind"] == "lm_call"
    assert record["verdict"]["outcome"] == "ok"
    assert record["inputs"]["model"] == "dummy"
    assert record["inputs"]["call_id"]
    assert "text" not in record["verdict"]
    # The prompt and the answer stay out of the record.
    dumped = json.dumps(record)
    assert "What color is the sky?" not in dumped
    assert "red" not in dumped

    chatty = RegulogDSPyCallback(include_lm_text=True)
    with dspy.context(lm=DummyLM([{"answer": "red"}]), callbacks=[chatty]):
        predictor(question="What color is the sky?")

    assert len(chatty.records) == 1
    (record,) = chatty.records
    assert record["verdict"]["kind"] == "lm_call"
    assert isinstance(record["verdict"].get("text"), str) and record["verdict"]["text"]
    # Even with the flag, the prompt stays out.
    assert "What color is the sky?" not in json.dumps(record)


def test_lm_exception_recorded_with_outcome_error():
    from dspy.utils.exceptions import LMUnexpectedError

    callback = RegulogDSPyCallback()
    predictor = dspy.Predict("question -> answer")
    lm = DummyLM([{"answer": "red"}])

    def exploded(*args, **kwargs):
        raise RuntimeError("model exploded")

    lm._format_answer_fields = exploded

    with dspy.context(lm=lm, callbacks=[callback]):
        with pytest.raises(LMUnexpectedError):
            predictor(question="What color is the sky?")

    assert len(callback.records) == 1
    (record,) = callback.records
    assert record["verdict"]["kind"] == "lm_call"
    assert record["verdict"]["outcome"] == "error"
    assert isinstance(record["verdict"]["exception_class"], str)
    assert record["verdict"]["exception_class"]
    assert "exploded" not in json.dumps(record)


def test_sink_failure_is_counted_never_raised():
    def broken_sink(record):
        raise RuntimeError("sink down")

    callback = RegulogDSPyCallback(sink=broken_sink)
    tool = dspy.Tool(lambda product, amount: "placed", name="place_order")

    with dspy.context(callbacks=[callback]):
        tool(product="Bitcoin", amount=50000)  # DSPy would swallow this too; ours must not raise

    assert callback.dropped == 1
    assert callback.records == []


def test_guard_tool_blocks_a_refused_call_before_the_function_runs(gate, e2e, book):
    tool = guard_tool(gate, dspy.Tool(book.place_order, name="place_order"))

    result = tool(**e2e.BLOCK)
    assert "COBS_22_2_1R" in result
    assert book.placed == []
    assert gate.decisions[-1]["verdict"] == "blocked"

    gate.client_profile = e2e.EXPERIENCED
    result = tool(**e2e.RELEASE)
    assert "ORDER PLACED" in result
    assert book.placed == [e2e.RELEASE]
