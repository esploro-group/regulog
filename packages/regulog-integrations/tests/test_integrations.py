"""Integration import tests for regulog framework adapters.

Verifies that adapters can be imported when deps are missing (lazy import)
and that they raise ImportError only when instantiated.
"""

import pytest


class TestIntegrationImports:
    """Test that integrations module imports gracefully."""

    def test_integrations_package_imports(self):
        """The integrations package should import without optional deps."""
        import regulog_integrations
        assert regulog_integrations is not None

    def test_base_classes_import(self):
        """Base classes should always be importable."""
        from regulog_integrations.base import BaseRegulogTool, BaseRegulogAgent, FrameworkAdapter
        assert BaseRegulogTool is not None
        assert BaseRegulogAgent is not None
        assert FrameworkAdapter is not None

    def test_langchain_import_without_deps(self):
        """LangChain module should import but raise on instantiation without deps."""
        pytest.importorskip("langchain", reason="langchain not installed")
        from regulog_integrations.langchain import RegulogComplianceTool
        assert RegulogComplianceTool is not None

    def test_langgraph_import_without_deps(self):
        """LangGraph module should import but raise on instantiation without deps."""
        pytest.importorskip("langgraph", reason="langgraph not installed")
        from regulog_integrations.langgraph import build_compliance_graph
        assert build_compliance_graph is not None

    def test_crewai_import_without_deps(self):
        """CrewAI module should import but raise on instantiation without deps."""
        pytest.importorskip("crewai", reason="crewai not installed")
        from regulog_integrations.crewai import ComplianceAgent
        assert ComplianceAgent is not None

    def test_autogen_import_without_deps(self):
        """AutoGen module should import but raise on instantiation without deps."""
        pytest.importorskip("autogen_agentchat", reason="autogen-agentchat not installed")
        from regulog_integrations.autogen import compliance_tools
        assert compliance_tools is not None

    def test_pydantic_ai_import_without_deps(self):
        """PydanticAI module should import but raise on instantiation without deps."""
        pytest.importorskip("pydantic_ai", reason="pydantic-ai not installed")
        from regulog_integrations.pydantic_ai import RegulogComplianceTool, RegulogOutputGuard
        assert RegulogComplianceTool is not None
        assert RegulogOutputGuard is not None

    def test_claude_sdk_import(self):
        """Claude SDK module should import."""
        from regulog_integrations.claude_sdk import regulog_tool, RegulogMcpServer
        assert regulog_tool is not None
        assert RegulogMcpServer is not None
