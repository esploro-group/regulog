"""Fact extraction must not invent evidence when a provider fails (#98)."""

import sys
from types import SimpleNamespace
from unittest.mock import Mock

import pytest

from regulog_carveout.extractors import run_extractors
from regulog_carveout.llm import LLMFactExtractor


SPECS = {"clear": SimpleNamespace(type="bool", values=None, doc="Terms are clear")}
TEXT = "Terms are clear"
FACT = {"name": "clear", "value": "true", "evidence": TEXT}


@pytest.mark.parametrize("reply,reason", [
    ({}, "facts list"), (None, "JSON object"), ([], "JSON object"),
    ({"refusal": "Cannot assess"}, "refused: Cannot assess"),
    ({"facts": None}, "facts list"), ({"facts": {}}, "facts list"),
    ({"facts": [FACT, None]}, "string name, value and evidence"),
    ({"facts": [FACT, {}]}, "string name, value and evidence"),
    ({"facts": [{**FACT, "value": True}]}, "string name, value and evidence"),
])
def test_invalid_structure_contributes_no_facts(reply, reason):
    extractor = LLMFactExtractor(complete=Mock(return_value=reply))
    assert extractor.extract(TEXT, None, SPECS) == []
    assert reason in extractor.last_note


@pytest.mark.parametrize("content,refusal,finish_reason,reason", [
    ("{}", None, "stop", "facts list"),
    (None, "Cannot assess", "stop", "refused: Cannot assess"),
    ('{"facts": []}', "Cannot assess", "stop", "refused: Cannot assess"),
    (None, None, "stop", "empty model content"),
    ("", None, "stop", "empty model content"),
    ('{"facts": [],}', None, "stop", "JSONDecodeError"),
    ("I cannot assess", None, "stop", "JSONDecodeError"),
    ('{"facts": []}', None, "length", "incomplete model response"),
    ('{"facts": []}', None, "content_filter", "incomplete model response"),
])
def test_openai_fact_response_matrix(monkeypatch, content, refusal, finish_reason, reason):
    response = SimpleNamespace(choices=[SimpleNamespace(
        message=SimpleNamespace(content=content, refusal=refusal), finish_reason=finish_reason,
    )])
    create = Mock(return_value=response)
    client = SimpleNamespace(chat=SimpleNamespace(completions=SimpleNamespace(create=create)))
    monkeypatch.setitem(sys.modules, "openai", SimpleNamespace(OpenAI=lambda: client))
    monkeypatch.setenv("OPENAI_API_KEY", "test")
    extractor = LLMFactExtractor()
    assert extractor.extract(TEXT, None, SPECS) == []
    assert reason in extractor.last_note


@pytest.mark.parametrize("error", [RuntimeError("HTTP 429"), RuntimeError("HTTP 500"),
                                   TimeoutError("timed out"), ConnectionError("aborted")])
def test_provider_failure_is_recorded_and_next_extractor_runs(error):
    failed = LLMFactExtractor(complete=Mock(side_effect=error))
    good = LLMFactExtractor(complete=Mock(return_value={"facts": [FACT]}))
    facts, report = run_extractors([failed, good], "fictional", TEXT, None, SPECS)
    assert len(facts) == 1
    assert facts[0].name == "clear"
    assert str(error) in report[0]["note"]
    assert report[0]["facts"] == []
    assert report[1]["facts"] == ["clear"]


def test_valid_empty_fact_list_clears_previous_failure():
    extractor = LLMFactExtractor(complete=Mock(side_effect=[{}, {"facts": []}, {"facts": [FACT]}]))
    assert extractor.extract(TEXT, None, SPECS) == []
    assert extractor.last_note
    assert extractor.extract(TEXT, None, SPECS) == []
    assert extractor.last_note is None
    facts = extractor.extract(TEXT, None, SPECS)
    assert len(facts) == 1
    assert facts[0].value is True


def test_client_initialization_failure_is_recorded(monkeypatch):
    monkeypatch.setenv("OPENAI_API_KEY", "test")
    monkeypatch.setitem(sys.modules, "openai", SimpleNamespace(
        OpenAI=Mock(side_effect=ValueError("invalid provider configuration")),
    ))
    extractor = LLMFactExtractor()
    assert extractor.extract(TEXT, None, SPECS) == []
    assert "invalid provider configuration" in extractor.last_note
