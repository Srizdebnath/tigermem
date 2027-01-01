from __future__ import annotations

from collections.abc import Mapping
from contextlib import AbstractAsyncContextManager
from typing import Any, NamedTuple, Protocol, TypeVar, runtime_checkable

from .models import CypherResult, Extraction, JsonValue, ParsedDocument

__all__ = [
    "Embedder",
    "EmbeddingVectors",
    "Extractor",
    "GraphPrimitives",
    "GraphStore",
    "LLMClient",
    "Provider",
    "RerankScores",
    "Reranker",
    "STORE_METHODS",
    "StorePlan",
]

EmbeddingVectors = list[list[float]]
RerankScores = list[float]

T = TypeVar("T")


class StorePlan(NamedTuple):
    relation: bool
    where: list[tuple[str, str, str, str | list[str]]]
    select: list[tuple[str, str]]
    order_by: list[tuple[str, str, bool]]
    limit: int


@runtime_checkable
class LLMClient(Protocol):
    async def generate(self, *, system: str, user: str, output: type[T]) -> T:
        """Return structured output matching the supplied Pydantic model."""
        ...


@runtime_checkable
class Extractor(Protocol):
    async def extract(self, document: ParsedDocument) -> Extraction: ...


@runtime_checkable
class Embedder(Protocol):
    async def embed(self, texts: list[str]) -> EmbeddingVectors:
        """Return one embedding vector per text, in input order."""
        ...


@runtime_checkable
class Reranker(Protocol):
    async def score(self, query: str, texts: list[str]) -> RerankScores:
        """Return one relevance score per candidate text, higher first."""
        ...


@runtime_checkable
class Provider(LLMClient, Embedder, Protocol):
    async def rerank(self, query: str, texts: list[str]) -> RerankScores:
        """Return one finite score per text in input order, higher first."""
        ...


@runtime_checkable
class GraphPrimitives(Protocol):
    async def run_cypher(
        self,
        query: str,
        params: Mapping[str, JsonValue] | None = None,
        *,
        timeout: float | None = None,
        max_rows: int | None = None,
    ) -> CypherResult:
        """Execute a single Cypher statement and return its rows."""
        ...

    async def get_node(self, ns: str, label: str, id: str, /) -> dict[str, Any] | None:
        """Read one node's properties by id, or None when absent."""
        ...

    async def node_exists(self, ns: str, label: str, id: str, /) -> bool:
        """Report whether a node exists."""
        ...

    async def lock_node(self, ns: str, label: str, id: str, /) -> None:
        """Acquire a write lock on a node; no-op on auto-commit stores."""
        ...

    async def upsert_node(
        self, ns: str, label: str, id: str, props: dict[str, Any], /, *, extra_label: str | None = None
    ) -> None:
        """Merge one node by id and set its properties."""
        ...

    async def upsert_nodes(
        self, ns: str, label: str, rows: list[tuple[str, dict[str, Any]]], /, *, extra_label: str | None = None
    ) -> None:
        """Merge multiple nodes of one label from (id, props) rows."""
        ...

    async def remove_node_label(self, ns: str, label: str, id: str, drop_label: str, /) -> None:
        """Remove a secondary label from a node."""
        ...

    async def match_nodes(
        self,
        ns: str,
        label: str,
        /,
        *,
        equals: dict[str, Any] | None = None,
        any_of: dict[str, Any] | None = None,
        skip: int = 0,
        limit: int = 1000,
        id_gt: str | None = None,
    ) -> list[dict[str, Any]]:
        """Read one page of nodes matching exact or any-of property filters."""
        ...

    async def count_nodes_in_ns(self, ns: str, label: str, /) -> int:
        """Count nodes of one label in a namespace."""
        ...

    async def count_edge_versions_in_ns(self, ns: str, /) -> dict[tuple[str, str, bool], int]:
        """Count edges in a namespace grouped by (from_label, to_label, is_current)."""
        ...

    async def count_nodes_by_ns(self, label: str, /) -> dict[str, int]:
        """Count nodes of one label per namespace."""
        ...

    async def delete_node(self, ns: str, label: str, id: str, /) -> None:
        """Detach-delete one node by id."""
        ...

    async def delete_nodes(self, ns: str, label: str, ids: list[str], /) -> None:
        """Detach-delete multiple nodes by id."""
        ...

    async def delete_nodes_by(self, ns: str, label: str, /, *, equals: dict[str, Any]) -> int:
        """Detach-delete nodes matching exact property values and return count deleted."""
        ...

    async def create_edge(
        self,
        ns: str,
        type: str,
        from_label: str,
        from_id: str,
        to_label: str,
        to_id: str,
        props: dict[str, Any],
        /,
    ) -> bool:
        """Create or update a directed typed edge and return whether both endpoints existed."""
        ...

    async def create_edges(
        self, ns: str, from_label: str, to_label: str, rows: list[tuple[str, str, str, dict[str, Any]]], /
    ) -> None:
        """Create or update multiple edges from (type, from_id, to_id, props) rows."""
        ...

    async def get_current_edge(self, ns: str, id: str, /) -> dict[str, Any] | None:
        """Read the current version of an edge by id, or None."""
        ...

    async def list_edge_versions(self, ns: str, id: str, /) -> list[dict[str, Any]]:
        """Read every stored revision of an edge by id."""
        ...

    async def update_current_edge(self, ns: str, id: str, props: dict[str, Any], /) -> None:
        """Update properties on the current version of an edge."""
        ...

    async def delete_edges(self, ns: str, id: str, revisions: list[int] | None = None, /) -> int:
        """Delete all revisions of an edge or only the specified revisions."""
        ...

    async def match_edges(
        self,
        ns: str,
        /,
        *,
        from_label: str,
        to_label: str | None = None,
        type: str | None = None,
        from_id: str | None = None,
        to_id: str | None = None,
        from_in: list[str] | None = None,
        to_in: list[str] | None = None,
        current_only: bool = False,
        equals: dict[str, Any] | None = None,
        skip: int = 0,
        limit: int = 1000,
        id_gt: str | None = None,
    ) -> list[dict[str, Any]]:
        """Read one page of edges between labels."""
        ...

    async def count_edges_by_ns(
        self, from_label: str, to_label: str, /, *, current_only: bool = False
    ) -> dict[str, int]:
        """Count edges between two labels grouped by namespace."""
        ...

    async def child_nodes(
        self,
        ns: str,
        parent_label: str,
        parent_id: str,
        edge_type: str,
        child_label: str,
        /,
    ) -> list[dict[str, Any]]:
        """Read nodes reachable from parent along edge_type."""
        ...

    async def delete_edges_touching_by_type(self, ns: str, label: str, id: str, type: str, /) -> None:
        """Delete every edge of one type into or out of a node."""
        ...


@runtime_checkable
class GraphStore(GraphPrimitives, Protocol):
    async def initialize(self) -> None:
        """Ensure schema, constraints, and required queries/indexes are installed."""
        ...

    def transaction(self) -> AbstractAsyncContextManager[GraphPrimitives]:
        """Group writes in a transaction or atomic batch context."""
        ...


STORE_METHODS: tuple[str, ...] = tuple(
    name for cls in (GraphPrimitives, GraphStore) for name in vars(cls) if not name.startswith("_")
)
