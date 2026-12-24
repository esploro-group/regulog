"""Optional retrieval support shared by the framework adapters."""

from typing import Any, List, Optional, Protocol


class SearchTool(Protocol):
    """The retrieval interface accepted by the adapters."""

    async def search(
        self, query: str, top_k: int = 5, domain: Optional[str] = None
    ) -> List[Any]:
        ...


def default_search_tool(framework: str) -> SearchTool:
    """Construct the bundled retriever only when retrieval is requested."""
    try:
        from regulog_search import ZVectorSearchTool
    except ModuleNotFoundError as exc:
        if exc.name != "regulog_search":
            raise
        raise ImportError(
            "Retrieval requires the search extra, or pass your own search_tool. "
            "From the regulog checkout root, run: "
            f"uv sync --frozen --package regulog-integrations --extra {framework} --extra search"
        ) from exc
    return ZVectorSearchTool()
