from __future__ import annotations

from collections.abc import Iterable
from contextlib import AbstractAsyncContextManager
from typing import Any, NamedTuple, Protocol, TypeVar, runtime_checkable

from .models import Extraction, ParsedDocument

__all__ = [
    "STORE_METHODS",
    "Embedder",
    "EmbeddingVectors",
    "Extractor",
    "GraphPrimitives",
    "GraphStore",
    "LLMClient",
    "Provider",
    "RerankScores",
    "Reranker",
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
        params: dict[str, Any] | None = None,
        *,
        timeout: float | None = None,
        max_rows: int = 1000,
    ) -> list[dict[str, Any]]:
        """Execute a single read-only Cypher statement and return its rows."""
        ...

    async def get_node(self, ns: str, label: str, node_id: str) -> dict[str, Any] | None:
        """Read one node's properties by id, or None when absent."""
        ...

    async def node_exists(self, ns: str, label: str, node_id: str) -> bool:
        """Report whether a node exists."""
        ...

    def lock_node(self, ns: str, label: str, node_id: str) -> AbstractAsyncContextManager[None]:
        """Acquire a write lock on a node; no-op on auto-commit stores."""
        ...

    async def upsert_node(
        self,
        ns: str,
        label: str,
        node_id: str,
        props: dict[str, Any] | None = None,
        *,
        extra_label: str | None = None,
    ) -> dict[str, Any]:
        """Merge one node by id and set its properties."""
        ...

    async def upsert_nodes(self, ns: str, nodes: Iterable[dict[str, Any]]) -> int:
        """Merge multiple nodes from dicts carrying label, id, props, and optional extra_label."""
        ...

    async def remove_node_label(self, ns: str, label: str, node_id: str, extra_label: str) -> bool:
        """Remove a secondary label from a node."""
        ...

    async def match_nodes(
        self,
        ns: str,
        label: str | None = None,
        *,
        where: dict[str, Any] | None = None,
        id_gt: str | None = None,
        skip: int = 0,
        limit: int = 1000,
    ) -> list[dict[str, Any]]:
        """Read one page of nodes matching exact property filters."""
        ...

    async def count_nodes_in_ns(self, ns: str, label: str | None = None) -> int:
        """Count nodes in a namespace, optionally restricted to one label."""
        ...

    async def count_nodes_by_ns(self, label: str | None = None) -> dict[str, int]:
        """Count nodes per namespace, optionally restricted to one label."""
        ...

    async def delete_node(self, ns: str, label: str, node_id: str) -> bool:
        """Detach-delete one node by id and return whether it existed."""
        ...

    async def delete_nodes(self, ns: str, label: str, node_ids: Iterable[str]) -> int:
        """Detach-delete multiple nodes by id and return count deleted."""
        ...

    async def delete_nodes_by(
        self,
        ns: str,
        label: str | None = None,
        *,
        where: dict[str, Any] | None = None,
    ) -> int:
        """Detach-delete nodes matching exact property values and return count deleted."""
        ...

    async def create_edge(
        self,
        ns: str,
        edge_type: str,
        edge_id: str,
        from_label: str,
        from_id: str,
        to_label: str,
        to_id: str,
        props: dict[str, Any] | None = None,
        *,
        revision: int = 1,
        is_current: bool = True,
    ) -> dict[str, Any]:
        """Create or update a directed typed edge revision and return the stored row."""
        ...

    async def create_edges(self, ns: str, edges: Iterable[dict[str, Any]]) -> int:
        """Create or update multiple edges and return count written."""
        ...

    async def get_current_edge(self, ns: str, edge_id: str) -> dict[str, Any] | None:
        """Read the current version of an edge by id, or None."""
        ...

    async def list_edge_versions(self, ns: str, edge_id: str) -> list[dict[str, Any]]:
        """Read every stored revision of an edge by id."""
        ...

    async def update_current_edge(
        self,
        ns: str,
        edge_id: str,
        props: dict[str, Any],
        *,
        is_current: bool | None = None,
    ) -> dict[str, Any] | None:
        """Update properties on the current version of an edge."""
        ...

    async def delete_edges(
        self,
        ns: str,
        edge_id: str,
        *,
        revisions: Iterable[int] | None = None,
    ) -> int:
        """Delete all revisions of an edge or only the specified revisions."""
        ...

    async def match_edges(
        self,
        ns: str,
        *,
        from_label: str | None = None,
        to_label: str | None = None,
        edge_type: str | None = None,
        from_id: str | None = None,
        to_id: str | None = None,
        current_only: bool = True,
        where: dict[str, Any] | None = None,
        id_gt: str | None = None,
        skip: int = 0,
        limit: int = 1000,
    ) -> list[dict[str, Any]]:
        """Read one page of edges matching the supplied filters."""
        ...

    async def count_edges_by_ns(self, *, current_only: bool = True) -> dict[str, int]:
        """Count edges per namespace, optionally counting only current versions."""
        ...

    async def count_edge_versions_in_ns(self, ns: str) -> int:
        """Count every edge revision in a namespace."""
        ...

    async def child_nodes(
        self,
        ns: str,
        from_label: str,
        from_id: str,
        *,
        edge_type: str | None = None,
        current_only: bool = True,
    ) -> list[dict[str, Any]]:
        """Read nodes reachable from a parent along outgoing edges."""
        ...

    async def delete_edges_touching_by_type(
        self,
        ns: str,
        node_id: str,
        edge_type: str,
        *,
        label: str | None = None,
    ) -> int:
        """Delete every edge of one type into or out of a node."""
        ...


@runtime_checkable
class GraphStore(GraphPrimitives, Protocol):
    async def initialize(self) -> None:
        """Ensure schema, constraints, and required queries/indexes are installed."""
        ...

    async def close(self) -> None:
        """Release backend resources; idempotent."""
        ...

    def transaction(self) -> AbstractAsyncContextManager[None]:
        """Group writes in a transaction or atomic batch context."""
        ...


STORE_METHODS: tuple[str, ...] = tuple(
    name for cls in (GraphPrimitives, GraphStore) for name in vars(cls) if not name.startswith("_")
)
