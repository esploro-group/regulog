# Changelog

All notable changes to `regulog-integrations` are recorded here. Format: [Keep a Changelog](https://keepachangelog.com/en/1.1.0/), versioning: [SemVer](https://semver.org/spec/v2.0.0.html).

## [Unreleased]

### Added
- Haystack confirmation strategy (`RegulogConfirmationStrategy`) for Agent `before_tool` hooks, fail closed (#155).
- Optional `facts_from(tool_name, tool_input)` hook on `ComplianceGate`, `ComplianceGate.guard` and `RegulogToolGuard`: passes a call's structured facts to verifiers that accept `facts`, such as `CarveoutVerifier`, and blocks the call if the hook raises or returns anything but a mapping (#90).
- Strands Agents: `RegulogIntervention`, an `InterventionHandler` that denies a tool call unless regulog releases it, and can pause for human approval on an escalated verdict. Extra: `regulog-integrations[strands]` (#87)
- DSPy: `RegulogDSPyCallback` records every `dspy.Tool` call and LM call as a regulog proof record; `guard_tool(gate, tool)` blocks a refused call before the function runs because DSPy swallows callback exceptions. New `dspy` extra (Python 3.10+), offline end-to-end tests with `DummyLM`, and a docs page. Fixes #140.
- `on_decision(record)` sink callback on `ComplianceGate`, `ComplianceGate.guard`, and `RegulogToolGuard`: invokes sync or async callbacks once per decision with a `make_proof_record` (or carveout `make_record`) proof artifact before the guarded action runs, failing closed and blocking execution if the sink raises (#91).
- Google ADK adapter: `RegulogAdkPlugin` checks each tool call with regulog before it runs (#79).
- CrewAI: `RegulogToolCallHook`, a before-tool-call hook that blocks any tool call regulog does not release, failing closed on errors (#83).
- PydanticAI adapter: `RegulogComplianceTool` and `RegulogRegulationRetriever` as typed PydanticAI `Tool`s, `RegulogOutputGuard` as an output validator (raises `ModelRetry` unless regulog releases the output, and fails closed), and `compliance_tools()`. Guarded actions use `ComplianceGate.guard`, which keeps the function's typed schema. New `pydantic-ai` extra (Python 3.10+), offline end-to-end tests with `FunctionModel`, and a docs page. Fixes #33.
- LangChain: `RegulogToolMiddleware`, an `AgentMiddleware` for `create_agent(middleware=[...])` that blocks any tool call regulog does not release (#84).
- Microsoft Agent Framework adapter: `RegulogFunctionMiddleware` checks each function call with regulog before it runs, and `RegulogApprovalAudit` records each tool-approval decision as a regulog proof record (#82).
- LangGraph: configure the retrieval `top_k` when building the compliance graph (default 5), or override it in the graph state per invocation. Fixes #14.
- `regulog_integrations.base.ComplianceGate`: `gate.guard(fn)` wraps an action so it only runs when regulog releases it; works as a LangChain, LangGraph `ToolNode`, CrewAI or AutoGen tool. Also `verify_payload`, `format_verdict`, `ComplianceBlocked`.
- Claude Agent SDK: `RegulogToolGuard`, a `PreToolUse` hook that denies a tool call unless regulog releases it. `RegulogMcpServer.sdk_server()` builds a real in-process MCP server (`create_sdk_mcp_server`); `RegulogAgentOptions(mcp_server=..., guard=...)` wires both in.
- CrewAI: `RegulogComplianceCrewTool` and `RegulogSearchCrewTool`.
- End-to-end tests for every adapter against the real framework, with offline or scripted models (`tests/test_e2e_*.py`), a test that runs every snippet in the integration docs (`tests/test_docs.py`), and a per-framework CI workflow that also tests each framework's newest release.

### Changed
- AutoGen: ported to `autogen-agentchat` 0.4+ (`compliance_tools()`, `RegulogComplianceAssistant(model_client=...)`). The `autogen` extra installs `autogen-agentchat` and `autogen-ext` instead of `pyautogen`. `register_compliance_tools` is removed. Fixes #22.
- LangChain: the tools have argument schemas; call them with `invoke` / `ainvoke`. The convenience `run(...)` methods are removed (they broke `BaseTool.invoke`); `RegulogComplianceTool.averify(...)` replaces the direct call.
- `RegulogAgentOptions`: `model` defaults to the Claude Code default (was `llama3.3:latest`), `continue_conversation` and `permission_mode` keep the SDK defaults (were `True` and `"acceptEdits"`), and `OLLAMA_*` variables are no longer copied into the session environment.
- The `claude` extra requires `claude-agent-sdk>=0.1.63` (the first release with the `skills` option).
- Every adapter fails closed: a verifier or search error gives an `escalated`, non-compliant result instead of raising.

### Fixed
- Preserve namespaced backend evidence from `extensions()` in result dicts without replacing standard verdict fields. Built-in payloads and field order are unchanged (#59).
- Replace unavailable PyPI install commands with source-checkout instructions; make `regulog-search` an explicit `search` extra and import it only when a default retriever is requested. Add dependency and clean-install regression checks for the PydanticAI extra (#116).
- LangChain: `tool.invoke()` raised `TypeError`, and the model was shown a single `kwargs` argument, so the scenario never reached the verifier.
- CrewAI: `ComplianceCrew` never gave its agent the regulog tools and dropped `kickoff(inputs=...)`, so the model answered without running regulog.
- `RegulogAgentOptions.for_demo(max_turns=...)` raised `TypeError`.

## [0.3.0] — 2026-04-30

### Added
- Initial extraction from the monolithic `regulog` package as part of the v1.0 modular workspace rollout.
- `regulog_integrations.base`: `BaseRegulogTool`, `BaseRegulogAgent`, `FrameworkAdapter` ABCs shared by every adapter.
- `regulog_integrations.langchain`: `RegulogComplianceTool`, `RegulogRegulationRetriever`, `RegulogDatalogExecutor`, `RegulogComplianceChain` — LangChain `BaseTool` and `Runnable` wrappers around the regulog verifier and retriever.
- `regulog_integrations.langgraph`: `ComplianceGraphBuilder`, `ComplianceState`, `build_compliance_graph` — pre-built three-node compliance state graph (search → verify → format).
- `regulog_integrations.crewai`: `ComplianceAgent`, `RegulationSearchTask`, `ComplianceVerifyTask`, `ComplianceCrew` — CrewAI agent and crew presets.
- `regulog_integrations.autogen`: `register_compliance_tools`, `RegulogComplianceAssistant` — AutoGen function registration plus a pre-configured assistant.
- `regulog_integrations.claude_sdk`: `regulog_tool` decorator, `RegulogMcpServer` — MCP-style tool registration for Claude Agent SDK pipelines.
- `regulog_integrations.agent_sdk_config`: `RegulogAgentOptions` — Claude Agent SDK preset tuned for regulog regulatory advisor workflows (was `regulog.agent_sdk.config`).

### Notes
- Each framework is an opt-in extra (`langchain`, `langgraph`, `crewai`, `autogen`, `claude`, `all`). Submodules whose extras are missing are simply absent from `regulog_integrations.__all__`; the top-level import always succeeds.
- All adapters now import exclusively from `regulog_core` (verifier, kernel) and `regulog_search` (retrieval). The legacy `regulog.tools.zvector_tool` and `regulog.verification.compliance_verifier` paths are no longer referenced.
