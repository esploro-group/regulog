"""Adapters must import and check supplied rules without retrieval (#116)."""

import importlib
import subprocess
import sys
from unittest.mock import AsyncMock, MagicMock

import pytest


def test_adapter_imports_and_gate_without_search():
    code = """
import asyncio
import importlib
import importlib.abc
import sys

class RejectSearch(importlib.abc.MetaPathFinder):
    def find_spec(self, fullname, path=None, target=None):
        if fullname == 'regulog_search' or fullname.startswith('regulog_search.'):
            raise AssertionError('Adapters must not import retrieval at module load')

sys.meta_path.insert(0, RejectSearch())
for name in ('langchain', 'langgraph', 'crewai', 'autogen', 'claude_sdk',
             'pydantic_ai', 'agent_framework', 'adk', 'dspy', 'strands_agents'):
    importlib.import_module('regulog_integrations.' + name)
from regulog_integrations.base import ComplianceGate
gate = ComplianceGate(regulations=[])
result = asyncio.run(gate.acheck('Buy Bitcoin'))
assert result['verdict'] == 'escalated'
assert result['compliant'] is False
"""
    result = subprocess.run([sys.executable, "-c", code], capture_output=True, text=True)
    assert result.returncode == 0, result.stdout + result.stderr


@pytest.mark.parametrize("module, flag, constructor, extra", [
    ("langchain", "LANGCHAIN_AVAILABLE", "RegulogComplianceTool", "langchain"),
    ("langgraph", "LANGGRAPH_AVAILABLE", "ComplianceGraphBuilder", "langgraph"),
    ("crewai", "CREWAI_AVAILABLE", "RegulogComplianceCrewTool", "crewai"),
    ("autogen", "AUTOGEN_AVAILABLE", "compliance_tools", "autogen"),
    ("claude_sdk", "CLAUDE_SDK_AVAILABLE", "RegulogToolGuard", "claude"),
    ("pydantic_ai", "PYDANTIC_AI_AVAILABLE", "RegulogComplianceTool", "pydantic-ai"),
    ("agent_framework", "AGENT_FRAMEWORK_AVAILABLE", "RegulogFunctionMiddleware", "agent-framework"),
    ("adk", "ADK_AVAILABLE", "RegulogAdkPlugin", "adk"),
    ("dspy", "DSPY_AVAILABLE", "RegulogDSPyCallback", "dspy"),
    ("strands_agents", "STRANDS_AVAILABLE", "RegulogIntervention", "strands"),
    ("haystack", "HAYSTACK_AVAILABLE", "RegulogConfirmationStrategy", "haystack"),
])
def test_missing_framework_hint(monkeypatch, module, flag, constructor, extra):
    adapter = importlib.import_module(f"regulog_integrations.{module}")
    monkeypatch.setattr(adapter, flag, False)
    with pytest.raises(ImportError) as error:
        instance = getattr(adapter, constructor)()
        if module == "claude_sdk":
            instance.hook_matcher()
    hint = str(error.value)
    assert "checkout root" in hint
    assert f"uv sync --frozen --package regulog-integrations --extra {extra}" in hint
    assert "pip install" not in hint


def test_missing_search_has_install_hint(monkeypatch):
    from regulog_integrations._search import default_search_tool

    monkeypatch.setitem(sys.modules, "regulog_search", None)
    with pytest.raises(ImportError, match="--extra search") as error:
        default_search_tool("pydantic-ai")
    assert "checkout root" in str(error.value)
    assert "search_tool" in str(error.value)


def test_broken_search_dependency_is_not_hidden(monkeypatch):
    import builtins

    from regulog_integrations._search import default_search_tool

    original = builtins.__import__

    def broken_import(name, *args, **kwargs):
        if name == "regulog_search":
            raise ModuleNotFoundError("Missing backend dependency", name="torch")
        return original(name, *args, **kwargs)

    monkeypatch.setattr(builtins, "__import__", broken_import)
    with pytest.raises(ModuleNotFoundError) as error:
        default_search_tool("pydantic-ai")
    assert error.value.name == "torch"


@pytest.mark.asyncio
async def test_pydantic_tools_without_search(monkeypatch, regulations, e2e):
    pytest.importorskip("pydantic_ai")
    from regulog_integrations.pydantic_ai import (
        RegulogComplianceTool,
        RegulogRegulationRetriever,
        compliance_tools,
    )

    monkeypatch.setitem(sys.modules, "regulog_search", None)
    check = RegulogComplianceTool(regulations=regulations, client_profile=e2e.NOVICE)
    e2e.assert_blocked_payload(await check("Buy £50,000 of Bitcoin"))
    assert check.as_tool().name == "regulog_compliance"
    with pytest.raises(ImportError, match="--extra search"):
        RegulogRegulationRetriever()

    search = MagicMock(search=AsyncMock(return_value=[]))
    retriever = RegulogRegulationRetriever(search_tool=search)
    assert await retriever("crypto", top_k=3) == []
    search.search.assert_awaited_once_with("crypto", top_k=3)
    assert len(compliance_tools(search_tool=search, regulations=regulations)) == 2


def test_import_without_haystack():
    code = """
import sys
sys.modules["haystack"] = None
import regulog_integrations
assert not hasattr(regulog_integrations, "RegulogConfirmationStrategy")
from regulog_integrations.haystack import HAYSTACK_AVAILABLE
assert not HAYSTACK_AVAILABLE
"""
    subprocess.run([sys.executable, "-c", code], check=True)
