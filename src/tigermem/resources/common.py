"""Shared base class for typed TigerMem resource namespaces."""

from __future__ import annotations

from collections.abc import Callable

from tigermem._ops import GraphOps
from tigermem.schema import Schema


class ResourceBase:
    """Base holder for backend-agnostic ``GraphOps``, namespace, and active schema."""

    def __init__(
        self,
        ops: GraphOps,
        ns: str,
        get_schema: Callable[[], Schema | None] | None = None,
    ) -> None:
        self._ops = ops
        self._ns = ns
        self._get_schema = get_schema or (lambda: None)

    @property
    def ns(self) -> str:
        return self._ns

    @property
    def schema(self) -> Schema | None:
        return self._get_schema()


__all__ = ["ResourceBase"]
