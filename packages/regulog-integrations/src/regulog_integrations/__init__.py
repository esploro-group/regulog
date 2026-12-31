"""regulog framework integrations.

Provides adapters for major Python agent frameworks:
- Microsoft Agent Framework (``regulog_integrations.agent_framework``)
- LangChain (``regulog_integrations.langchain``)
- LangGraph (``regulog_integrations.langgraph``)
- CrewAI (``regulog_integrations.crewai``)
- AutoGen (``regulog_integrations.autogen``)
- PydanticAI (``regulog_integrations.pydantic_ai``)
- Claude Agent SDK (``regulog_integrations.claude_sdk``)
- Google ADK (``regulog_integrations.adk``)

Each submodule is imported lazily so missing optional dependencies do not
break top-level imports of this package.
"""

__version__ = "0.3.0"

__all__ = ["__version__"]

# Lazy imports — each integration is only loaded when its extras are installed
try:
    from regulog_integrations import agent_framework as _agent_framework  # noqa: F401
    __all__.append("agent_framework")
except ImportError:
    pass

try:
    from regulog_integrations import langchain as _langchain  # noqa: F401
    __all__.append("langchain")
except ImportError:
    pass

try:
    from regulog_integrations import langgraph as _langgraph  # noqa: F401
    __all__.append("langgraph")
except ImportError:
    pass

try:
    from regulog_integrations import crewai as _crewai  # noqa: F401
    __all__.append("crewai")
except ImportError:
    pass

try:
    from regulog_integrations import autogen as _autogen  # noqa: F401
    __all__.append("autogen")
except ImportError:
    pass

try:
    from regulog_integrations import pydantic_ai as _pydantic_ai  # noqa: F401
    __all__.append("pydantic_ai")
except ImportError:
    pass

try:
    from regulog_integrations import claude_sdk as _claude_sdk  # noqa: F401
    __all__.append("claude_sdk")
except ImportError:
    pass

try:
    from regulog_integrations import adk as _adk
    __all__.append("adk")
    if _adk.ADK_AVAILABLE:
        from regulog_integrations.adk import RegulogAdkPlugin  # noqa: F401
        __all__.append("RegulogAdkPlugin")
except ImportError:
    pass

try:
    from regulog_integrations import strands_agents as _strands_agents
    __all__.append("strands_agents")
    if _strands_agents.STRANDS_AVAILABLE:
        from regulog_integrations.strands_agents import RegulogIntervention  # noqa: F401
        __all__.append("RegulogIntervention")
except ImportError:
    pass

# RegulogAgentOptions is the user-facing handle for the Claude SDK preset.
try:
    from regulog_integrations.agent_sdk_config import RegulogAgentOptions  # noqa: F401
    __all__.append("RegulogAgentOptions")
except ImportError:
    pass

from regulog_integrations import haystack as _haystack

__all__.append("haystack")
if _haystack.HAYSTACK_AVAILABLE:
    from regulog_integrations.haystack import RegulogConfirmationStrategy  # noqa: F401
    __all__.append("RegulogConfirmationStrategy")
