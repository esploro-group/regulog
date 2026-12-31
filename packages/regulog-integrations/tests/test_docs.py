"""Run every Python snippet in the integration docs.

Each file's ```python blocks run in order in one namespace, from the repo
root, so a later block can use names from an earlier one. Top-level
``await`` is allowed. A block directly after ``<!-- doctest: live-llm -->``
calls a live model: it is compiled and its imports are run (a model provider's
package may be missing), but the block itself is not. A block directly after
``<!-- doctest: carveout -->`` uses the carveout backend: it is always compiled,
and run only when carveout and regulog-carveout are installed (the CI
``carveout`` job installs both). A file is skipped when a framework it needs is
not installed.
"""

import ast
import asyncio
import importlib.util
import re
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[3]

#: doc file -> modules its snippets need
DOCS = {
    "packages/regulog-integrations/README.md": [
        "langchain", "langgraph", "crewai", "autogen_agentchat", "claude_agent_sdk",
        "pydantic_ai"],
    "README.md": [],
    "documentation/docs/integrations/index.md": [],
    "documentation/docs/integrations/local-models.md": [],
    "documentation/docs/integrations/adk.md": ["google.adk"],
    "documentation/docs/integrations/agent-framework.md": ["agent_framework"],
    "documentation/docs/integrations/dspy.md": ["dspy"],
    "documentation/docs/integrations/strands.md": ["strands"],
    "documentation/docs/integrations/haystack.md": ["haystack"],
    "documentation/docs/integrations/langchain.md": ["langchain"],
    "documentation/docs/integrations/langgraph.md": ["langgraph"],
    "documentation/docs/integrations/crewai.md": ["crewai"],
    "documentation/docs/integrations/autogen.md": ["autogen_agentchat", "autogen_ext"],
    "documentation/docs/integrations/claude-sdk.md": ["claude_agent_sdk"],
    "documentation/docs/integrations/pydantic-ai.md": ["pydantic_ai"],
    "documentation/docs/integrations/agent-harnesses.md": [],
    "documentation/docs/reference/agent-sdk.md": ["claude_agent_sdk"],
}

BLOCK = re.compile(r"(<!-- doctest: (?P<mark>[\w-]+) -->\s*\n)?```python\n(?P<src>.*?)```", re.S)


def snippets(path: Path):
    for m in BLOCK.finditer(path.read_text()):
        line = path.read_text()[: m.start("src")].count("\n") + 1
        yield line, m.group("mark"), m.group("src")


def _run(src: str, ns: dict, name: str) -> None:
    code = compile(src, name, "exec", flags=ast.PyCF_ALLOW_TOP_LEVEL_AWAIT)
    result = eval(code, ns)
    if asyncio.iscoroutine(result):
        asyncio.run(result)


def _check_imports(src: str, ns: dict, name: str) -> None:
    """Run a live-LLM block's imports. A model-provider package that is not
    installed (``ModuleNotFoundError`` for a non-regulog module) is tolerated;
    a missing regulog name, or a name missing from an installed package, fails."""
    for node in ast.parse(src).body:
        if not isinstance(node, (ast.Import, ast.ImportFrom)):
            continue
        try:
            _run(ast.unparse(node), ns, name)
        except ModuleNotFoundError as exc:
            if (exc.name or "").startswith("regulog"):
                raise


@pytest.mark.parametrize("doc", sorted(DOCS))
def test_doc_snippets_run(doc, monkeypatch, capsys):
    for module in DOCS[doc]:
        pytest.importorskip(module, reason=f"{doc} needs {module}")
    monkeypatch.chdir(ROOT)
    path = ROOT / doc
    ns: dict = {"__name__": "__doc_snippet__"}
    ran = 0
    for line, mark, src in snippets(path):
        name = f"{doc}:{line}"
        if mark == "live-llm":
            compile(src, name, "exec", flags=ast.PyCF_ALLOW_TOP_LEVEL_AWAIT)
            _check_imports(src, dict(ns), name)
            continue
        if mark == "carveout":
            compile(src, name, "exec", flags=ast.PyCF_ALLOW_TOP_LEVEL_AWAIT)
            if not all(importlib.util.find_spec(m) for m in ("carveout", "regulog_carveout")):
                continue
            mark = None
        assert mark is None, f"{name}: unknown doctest marker {mark!r}"
        try:
            _run(src, ns, name)
        except Exception as exc:  # pragma: no cover - the message is the point
            raise AssertionError(f"snippet at {name} failed: {exc!r}") from exc
        ran += 1
    if not ran and doc != "README.md":
        pytest.skip(f"{doc} has no runnable snippet")


def test_every_integration_page_is_covered():
    pages = {p.relative_to(ROOT).as_posix()
             for p in (ROOT / "documentation/docs/integrations").glob("*.md")}
    assert pages <= set(DOCS)


def test_ui_adapter_snippets_run(monkeypatch):
    """The adapter snippets `regulog ui` shows, run with stand-ins for their placeholders."""
    for module in ("langchain", "langgraph", "crewai", "autogen_agentchat", "claude_agent_sdk"):
        pytest.importorskip(module)
    import json

    from autogen_ext.models.replay import ReplayChatCompletionClient
    from crewai import BaseLLM
    from regulog_core.samples.tour import ADAPTER_SNIPPETS
    from regulog_search import ZVectorSearchTool

    class FinalAnswerLLM(BaseLLM):
        def __init__(self):
            super().__init__(model="scripted")

        def call(self, *args, **kwargs):
            return "Thought: done\nFinal Answer: ok"

    monkeypatch.chdir(ROOT)
    rules = json.loads((ROOT / "examples/data/fca_sample_regulations.json").read_text())
    search = ZVectorSearchTool()
    search.load_regulations(rules)
    python = [s for s in ADAPTER_SNIPPETS if not s["code"].lstrip().startswith("curl")]
    assert {s["framework"] for s in python} == {
        "LangGraph", "LangChain", "CrewAI", "AutoGen", "Claude Agent SDK"}
    for snippet in python:
        ns = {
            "rules": rules, "my_search": search, "my_llm": FinalAnswerLLM(),
            "request": "Put £50,000 of my savings into Bitcoin",
            "profile": {"knowledge_score": 2, "is_retail": True},
            "my_client": ReplayChatCompletionClient(["ok"], model_info={
                "vision": False, "function_calling": True, "json_output": False,
                "family": "unknown", "structured_output": False}),
        }
        _run(snippet["code"], ns, f"ADAPTER_SNIPPETS[{snippet['framework']}]")
