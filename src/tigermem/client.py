"""Async ``TigerMem`` and synchronous ``SyncTigerMem`` client entry points."""

from __future__ import annotations

import asyncio
import inspect
import threading
from typing import Any, Mapping

from tigermem._cypher_guard import assert_read_only_cypher
from tigermem._ops import GraphOps
from tigermem.protocols import GraphStore
from tigermem.resources import (
    DecisionsResource,
    EntitiesResource,
    MaintenanceResource,
    PreferencesResource,
    RelationsResource,
    SourcesResource,
)
from tigermem.schema import Schema, load_schema, save_schema
from tigermem.tiers import PRESETS, clamp, require_level


class TigerMem:
    """Async TigerMem context-graph client."""

    def __init__(
        self,
        store: GraphStore,
        *,
        ns: str = "default",
        schema: Schema | None = None,
        preset: str = "balanced",
        max_tier: str | None = None,
        tier_overrides: Mapping[str, str] | None = None,
    ) -> None:
        self._store = store
        self._ns = ns
        self._schema = schema
        self._ops = GraphOps(store)

        require_level("preset", preset)
        level = preset
        resolved = dict(PRESETS[level])
        for cap, tier in (tier_overrides or {}).items():
            resolved[cap] = tier
        if max_tier is not None:
            require_level("max_tier", max_tier)
            ceiling_level = max_tier
            resolved = {cap: clamp(cap, tier, ceiling_level) for cap, tier in resolved.items()}
        self._tiers: dict[str, str] = resolved

        get_schema = lambda: self._schema  # noqa: E731
        self.entities = EntitiesResource(self._ops, ns, get_schema)
        self.relations = RelationsResource(self._ops, ns, get_schema)
        self.preferences = PreferencesResource(self._ops, ns, get_schema)
        self.decisions = DecisionsResource(self._ops, ns, get_schema)
        self.sources = SourcesResource(self._ops, ns, get_schema)
        self.maintenance = MaintenanceResource(self._ops, ns, get_schema)

    @property
    def store(self) -> GraphStore:
        return self._store

    @property
    def ns(self) -> str:
        return self._ns

    @property
    def ops(self) -> GraphOps:
        return self._ops

    @property
    def schema(self) -> Schema | None:
        return self._schema

    @property
    def tiers(self) -> dict[str, str]:
        return dict(self._tiers)

    async def initialize(self) -> None:
        """Initialize the underlying store."""
        await self._store.initialize()

    async def close(self) -> None:
        """Close the underlying store (idempotent)."""
        await self._store.close()

    async def __aenter__(self) -> TigerMem:
        await self.initialize()
        return self

    async def __aexit__(self, exc_type: Any, exc: Any, tb: Any) -> None:
        await self.close()

    def set_schema(self, schema: Schema | None) -> None:
        """Replace the in-memory active TBox schema."""
        self._schema = schema

    async def save_schema(self, schema: Schema | None = None) -> Schema:
        """Persist the given (or active) schema into the current namespace."""
        target = schema if schema is not None else self._schema
        if target is None:
            raise ValueError("No schema provided and no active schema is set")
        saved = await save_schema(self._store, self._ns, target)
        self._schema = saved
        return saved

    async def load_schema(self) -> Schema | None:
        """Load the persisted schema for the current namespace and activate it."""
        loaded = await load_schema(self._store, self._ns)
        self._schema = loaded
        return loaded

    async def run_cypher(
        self,
        query: str,
        params: Mapping[str, Any] | None = None,
        *,
        timeout: float = 30.0,
        max_rows: int = 1000,
    ) -> list[dict[str, Any]]:
        """Execute a validated read-only Cypher query against the underlying store."""
        safe_query = assert_read_only_cypher(query)
        rows = await self._store.run_cypher(
            safe_query, dict(params or {}), timeout=timeout, max_rows=max_rows
        )
        return list(rows)[:max_rows]


class _SyncResourceProxy:
    """Forwards async resource method calls through ``SyncTigerMem._run``."""

    def __init__(self, target: Any, runner: Any) -> None:
        self._target = target
        self._runner = runner

    def __getattr__(self, name: str) -> Any:
        attr = getattr(self._target, name)
        if not callable(attr):
            return attr

        def wrapper(*args: Any, **kwargs: Any) -> Any:
            result = attr(*args, **kwargs)
            if inspect.isawaitable(result):
                return self._runner(result)
            return result

        return wrapper


class SyncTigerMem:
    """Synchronous wrapper around ``TigerMem`` for scripts and notebooks.

    Runs coroutines on a dedicated background event loop thread so it works
    cleanly even when called from inside an already-running event loop.
    """

    def __init__(self, store: GraphStore, **kwargs: Any) -> None:
        self._client = TigerMem(store, **kwargs)
        self._loop = asyncio.new_event_loop()
        self._thread = threading.Thread(target=self._loop.run_forever, daemon=True)
        self._thread.start()
        self._closed = False

        self.entities = _SyncResourceProxy(self._client.entities, self._run)
        self.relations = _SyncResourceProxy(self._client.relations, self._run)
        self.preferences = _SyncResourceProxy(self._client.preferences, self._run)
        self.decisions = _SyncResourceProxy(self._client.decisions, self._run)
        self.sources = _SyncResourceProxy(self._client.sources, self._run)
        self.maintenance = _SyncResourceProxy(self._client.maintenance, self._run)

    def _run(self, coro: Any) -> Any:
        fut = asyncio.run_coroutine_threadsafe(coro, self._loop)
        return fut.result()

    @property
    def ns(self) -> str:
        return self._client.ns

    @property
    def schema(self) -> Schema | None:
        return self._client.schema

    @property
    def tiers(self) -> dict[str, str]:
        return self._client.tiers

    def initialize(self) -> None:
        self._run(self._client.initialize())

    def close(self) -> None:
        if self._closed:
            return
        self._closed = True
        try:
            self._run(self._client.close())
        finally:
            self._loop.call_soon_threadsafe(self._loop.stop)
            self._thread.join(timeout=5.0)
            self._loop.close()

    def __enter__(self) -> SyncTigerMem:
        self.initialize()
        return self

    def __exit__(self, exc_type: Any, exc: Any, tb: Any) -> None:
        self.close()

    def set_schema(self, schema: Schema | None) -> None:
        self._client.set_schema(schema)

    def save_schema(self, schema: Schema | None = None) -> Schema:
        return self._run(self._client.save_schema(schema))

    def load_schema(self) -> Schema | None:
        return self._run(self._client.load_schema())

    def run_cypher(
        self,
        query: str,
        params: Mapping[str, Any] | None = None,
        *,
        timeout: float = 30.0,
        max_rows: int = 1000,
    ) -> list[dict[str, Any]]:
        return self._run(
            self._client.run_cypher(query, params, timeout=timeout, max_rows=max_rows)
        )


__all__ = ["SyncTigerMem", "TigerMem"]
