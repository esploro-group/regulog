"""AutoGen integration for regulog (``autogen-agentchat`` 0.4+ API).

Exposes regulog as AutoGen ``FunctionTool`` objects and a pre-configured
``AssistantAgent``. The legacy 0.2 ``ConversableAgent.register_function`` API
is not supported: the ``pyautogen`` package now resolves to a shim with no
``autogen`` module (issue #22).

To guard an action tool (only run it when regulog releases it), wrap the
function with :class:`regulog_integrations.base.ComplianceGate` and pass it to
``FunctionTool`` or straight into ``AssistantAgent(tools=[...])``.

From the regulog checkout root: ``uv sync --frozen --package regulog-integrations --extra autogen`` (Python 3.10+).
"""

from typing import Any, Dict, List, Mapping, Optional

from regulog_core import ComplianceVerifier
from regulog_integrations._search import SearchTool, default_search_tool

from regulog_integrations.base import ComplianceGate, format_verdict, verify_payload

try:
    from autogen_agentchat.agents import AssistantAgent
    from autogen_core.tools import FunctionTool
    AUTOGEN_AVAILABLE = True
except ImportError:
    AUTOGEN_AVAILABLE = False
    AssistantAgent = None
    FunctionTool = None

_INSTALL_HINT = (
    "AutoGen is not installed. From the regulog checkout root, run: "
    "uv sync --frozen --package regulog-integrations --extra autogen"
)


def compliance_tools(
    search_tool: Optional[SearchTool] = None,
    verifier: Optional[ComplianceVerifier] = None,
    regulations: Optional[List[Any]] = None,
    client_profile: Optional[Mapping[str, Any]] = None,
) -> List[Any]:
    """Return regulog's three tools as AutoGen ``FunctionTool`` objects.

    * ``search_regulations(query, top_k=5)``: list of regulations.
    * ``verify_compliance(scenario, client_profile)``: the result dict; never
      raises (a verifier error gives an ``escalated`` result).
    * ``format_response(compliance_result)``: text with the verdict, cited
      regulation IDs and the proof ID.

    ``regulations`` fixes the rule set; otherwise the verifier uses
    ``search_tool``. ``client_profile`` pins the profile so the model cannot
    change it.
    """
    if not AUTOGEN_AVAILABLE:
        raise ImportError(_INSTALL_HINT)

    _search_tool = search_tool or default_search_tool("autogen")
    _verifier = verifier or ComplianceVerifier(search_tool=_search_tool)
    _pinned = client_profile

    async def search_regulations(query: str, top_k: int = 5) -> List[Dict[str, Any]]:
        """Search for regulations relevant to a query."""
        results = await _search_tool.search(query, top_k=top_k)
        return [
            {"id": r.id, "title": r.title, "text": r.text, "authority": r.authority}
            for r in results
        ]

    async def verify_compliance(
        scenario: str, client_profile: Optional[Dict[str, Any]] = None,
    ) -> Dict[str, Any]:
        """Verify a proposed investment action. Act only if 'compliant' is true."""
        profile = _pinned if _pinned is not None else client_profile
        return await verify_payload(_verifier, scenario, profile, regulations)

    def format_response(compliance_result: Dict[str, Any]) -> str:
        """Format a compliance result as text citing regulation IDs and the proof ID."""
        return format_verdict(compliance_result)

    return [
        FunctionTool(search_regulations, description=search_regulations.__doc__ or ""),
        FunctionTool(verify_compliance, description=verify_compliance.__doc__ or ""),
        FunctionTool(format_response, description=format_response.__doc__ or ""),
    ]


class RegulogComplianceAssistant:
    """A pre-configured AutoGen ``AssistantAgent`` with regulog's tools.

    ``model_client`` is any AutoGen ``ChatCompletionClient`` (for example
    ``autogen_ext.models.openai.OpenAIChatCompletionClient``, or
    ``autogen_ext.models.replay.ReplayChatCompletionClient`` in tests).
    ``tools`` adds your own tools (for example a ``ComplianceGate``-guarded
    action) next to regulog's. The underlying agent is ``.agent``.
    """

    SYSTEM_MESSAGE = """You are a regulatory-aligned investment advisor.
You only make recommendations that are mathematically proven to be compliant.
You cite specific regulations in every response.

Before making any recommendation:
1. Call search_regulations to retrieve relevant regulations
2. Call verify_compliance to generate and execute a formal proof
3. Call format_response to produce the final client-facing answer

Always cite regulation IDs (e.g., PRIN_2A_4_1R, COBS_10_2_1R).
Always include the proof ID in your response.
"""

    def __init__(
        self,
        model_client: Any,
        name: str = "regulog_compliance_assistant",
        search_tool: Optional[SearchTool] = None,
        verifier: Optional[ComplianceVerifier] = None,
        regulations: Optional[List[Any]] = None,
        client_profile: Optional[Mapping[str, Any]] = None,
        tools: Optional[List[Any]] = None,
        **agent_kwargs: Any,
    ):
        if not AUTOGEN_AVAILABLE:
            raise ImportError(_INSTALL_HINT)
        self.tools = compliance_tools(search_tool, verifier, regulations, client_profile)
        self.agent = AssistantAgent(
            name=name,
            model_client=model_client,
            tools=[*self.tools, *(tools or [])],
            system_message=agent_kwargs.pop("system_message", self.SYSTEM_MESSAGE),
            **agent_kwargs,
        )


__all__ = ["ComplianceGate", "compliance_tools", "RegulogComplianceAssistant"]
