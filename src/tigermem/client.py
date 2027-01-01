"""Async ``TigerMem`` and synchronous ``SyncTigerMem`` client entry points."""

from __future__ import annotations

import asyncio
import inspect
import threading
from collections.abc import Mapping, Sequence
from datetime import datetime, timezone
from typing import Any

from tigermem._cypher_guard import assert_read_only_cypher
from tigermem._diff import GraphDiffResult, graph_diff
from tigermem._ops import GraphOps
from tigermem.citations import (
    AnswerabilityReport,
    CitationReport,
)
from tigermem.citations import check_answerable as _check_answerable
from tigermem.citations import check_citations as _check_citations
from tigermem.contradiction import RelationRecord
from tigermem.extraction.chunking import Chunk
from tigermem.insert import InsertNamespace
from tigermem.protocols import GraphStore
from tigermem.resolution import EntityCandidate
from tigermem.resources import (
    DecisionsResource,
    EntitiesResource,
    MaintenanceResource,
    PreferencesResource,
    RelationsResource,
    SourcesResource,
)
from tigermem.retrieval import (
    NeighborEntry,
    PathResult,
    RetrievalResult,
    SearchHit,
)
from tigermem.retrieval import neighbors as _neighbors
from tigermem.retrieval import retrieve as _retrieve
from tigermem.retrieval import search as _search
from tigermem.retrieval import shortest_path as _shortest_path
from tigermem.schema import Schema, load_schema, save_schema
from tigermem.tiers import PRESETS, clamp, require_level


def _utc_now_iso() -> str:
    return datetime.now(timezone.utc).isoformat().replace("+00:00", "Z")


class _GraphStoreInsertBackend:
    """Real ``InsertBackend`` adapter backed directly by a ``GraphStore``."""

    def __init__(self, store: GraphStore, ns: str) -> None:
        self._store = store
        self._ns = ns

    async def has_source_version(self, source_id: str, source_version_id: str) -> bool:
        node = await self._store.get_node(self._ns, "SourceVersion", source_version_id)
        if node is None:
            return False
        props = node.get("properties") or {}
        return props.get("source_id") == source_id

    async def list_entities(self) -> list[EntityCandidate]:
        nodes = await self._store.match_nodes(self._ns, label="Entity", limit=100_000)
        out: list[EntityCandidate] = []
        for n in nodes:
            props = n.get("properties") or {}
            out.append(
                EntityCandidate(
                    id=str(n["id"]),
                    type=str(props.get("type") or n.get("label") or "Entity"),
                    name=str(props.get("name") or n["id"]),
                    aliases=tuple(props.get("aliases") or ()),
                    external_ids=dict(props.get("external_ids") or {}),
                )
            )
        return out

    async def upsert_entity(self, record: dict[str, Any]) -> str:
        eid = str(record["id"])
        existing = await self._store.get_node(self._ns, "Entity", eid)
        now = _utc_now_iso()
        props = dict(record)
        props.setdefault("created_at", (existing or {}).get("properties", {}).get("created_at", now))
        props["updated_at"] = now
        await self._store.upsert_node(self._ns, "Entity", eid, props)
        return eid

    async def list_current_relations(self) -> list[RelationRecord]:
        edges = await self._store.match_edges(self._ns, current_only=True, limit=100_000)
        out: list[RelationRecord] = []
        for e in edges:
            props = e.get("properties") or {}
            out.append(
                RelationRecord(
                    id=str(e["id"]),
                    from_id=str(e["from_id"]),
                    type=str(e["type"]),
                    to_id=str(e["to_id"]),
                    event_time=props.get("event_time"),
                    valid_to=props.get("valid_to"),
                    is_current=bool(e.get("is_current", True)),
                    certified=props.get("certified"),
                    invalidated_by=props.get("invalidated_by"),
                    properties=dict(props.get("properties") or {}),
                )
            )
        return out

    async def upsert_relation(self, record: dict[str, Any]) -> str:
        rid = str(record["id"])
        from_id = str(record.get("from_id") or record.get("from_entity"))
        to_id = str(record.get("to_id") or record.get("to_entity"))
        rel_type = str(record["type"])
        now = _utc_now_iso()
        # Ensure endpoint nodes exist for stores with edge FK constraints.
        if not await self._store.node_exists(self._ns, "Entity", from_id):
            await self._store.upsert_node(
                self._ns,
                "Entity",
                from_id,
                {"id": from_id, "type": "Entity", "name": from_id, "created_at": now, "updated_at": now},
            )
        if not await self._store.node_exists(self._ns, "Entity", to_id):
            await self._store.upsert_node(
                self._ns,
                "Entity",
                to_id,
                {"id": to_id, "type": "Entity", "name": to_id, "created_at": now, "updated_at": now},
            )
        versions = await self._store.list_edge_versions(self._ns, rid)
        next_rev = (max(int(v["revision"]) for v in versions) + 1) if versions else 1
        for v in versions:
            if v.get("is_current"):
                await self._store.update_current_edge(self._ns, rid, {"updated_at": now}, is_current=False)
        props = dict(record)
        props.setdefault("created_at", now)
        props["updated_at"] = now
        await self._store.create_edge(
            self._ns,
            rel_type,
            rid,
            "Entity",
            from_id,
            "Entity",
            to_id,
            props,
            revision=next_rev,
            is_current=True,
        )
        return rid

    async def retire_relation(
        self,
        relation_id: str,
        *,
        valid_to: str | None,
        invalidated_by: str | None,
    ) -> None:
        now = _utc_now_iso()
        patch: dict[str, Any] = {"valid_to": valid_to, "invalidated_at": valid_to or now, "updated_at": now}
        if invalidated_by is not None:
            patch["invalidated_by"] = invalidated_by
        await self._store.update_current_edge(self._ns, relation_id, patch, is_current=False)

    async def upsert_preference(self, record: dict[str, Any]) -> str:
        pid = str(record["id"])
        now = _utc_now_iso()
        props = dict(record)
        props.setdefault("created_at", now)
        props["updated_at"] = now
        await self._store.upsert_node(self._ns, "Preference", pid, props)
        return pid

    async def upsert_decision(self, record: dict[str, Any]) -> str:
        did = str(record["id"])
        now = _utc_now_iso()
        props = dict(record)
        props.setdefault("created_at", now)
        props["updated_at"] = now
        await self._store.upsert_node(self._ns, "Decision", did, props)
        return did

    async def record_source_version(
        self,
        source_id: str,
        source_version_id: str,
        *,
        chunks: Sequence[Chunk],
        fact_ids: Sequence[str],
    ) -> None:
        now = _utc_now_iso()
        chunk_ids: list[str] = []
        for idx, chunk in enumerate(chunks):
            cid = f"{source_version_id}:chunk:{idx}"
            chunk_ids.append(cid)
            await self._store.upsert_node(
                self._ns,
                "Chunk",
                cid,
                {
                    "id": cid,
                    "chunk_id": cid,
                    "source_id": source_id,
                    "source_version_id": source_version_id,
                    "index": idx,
                    "text": chunk.text,
                    "start_char": chunk.start_offset,
                    "end_char": chunk.end_offset,
                    "token_count": chunk.token_count,
                    "section": chunk.section,
                    "heading_level": chunk.heading_level,
                    "created_at": now,
                    "updated_at": now,
                },
            )
        await self._store.upsert_node(
            self._ns,
            "SourceVersion",
            source_version_id,
            {
                "id": source_version_id,
                "source_id": source_id,
                "source_version_id": source_version_id,
                "chunk_ids": chunk_ids,
                "fact_ids": list(fact_ids),
                "created_at": now,
                "updated_at": now,
            },
        )

    async def list_facts_for_other_versions(self, source_id: str, keep_version_id: str) -> set[str]:
        svs = await self._store.match_nodes(self._ns, label="SourceVersion", limit=100_000)
        keep_facts: set[str] = set()
        other_facts: set[str] = set()
        for sv in svs:
            props = sv.get("properties") or {}
            if props.get("source_id") != source_id:
                continue
            fids = {str(fid) for fid in (props.get("fact_ids") or ())}
            if props.get("source_version_id") == keep_version_id:
                keep_facts.update(fids)
            else:
                other_facts.update(fids)
        return other_facts - keep_facts

    async def retire_fact(self, fact_id: str, *, source_id: str) -> None:
        now = _utc_now_iso()
        updated = await self._store.update_current_edge(
            self._ns,
            fact_id,
            {"invalidated_at": now, "retired_from_source": source_id, "updated_at": now},
            is_current=False,
        )
        if updated is not None:
            return
        for lbl in ("Preference", "Decision", "Entity"):
            node = await self._store.get_node(self._ns, lbl, fact_id)
            if node is not None:
                props = dict(node.get("properties") or {})
                props["retired"] = True
                props["retired_from_source"] = source_id
                props["updated_at"] = now
                await self._store.upsert_node(self._ns, lbl, fact_id, props)
                return

    async def record_evidence(self, record: dict[str, Any]) -> None:
        fact_id = str(record.get("fact_id") or "")
        chunk_idx = record.get("chunk_index", 0)
        sv_id = str(record.get("source_version_id") or "")
        ev_id = f"ev:{sv_id}:{fact_id}:{chunk_idx}"
        props = dict(record)
        props["id"] = ev_id
        props.setdefault("created_at", _utc_now_iso())
        await self._store.upsert_node(self._ns, "Evidence", ev_id, props)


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
        self.insert = InsertNamespace(_GraphStoreInsertBackend(store, ns))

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
        rows = await self._store.run_cypher(safe_query, dict(params or {}), timeout=timeout, max_rows=max_rows)
        return list(rows)[:max_rows]

    async def retrieve(self, query: str, **kwargs: Any) -> RetrievalResult:
        """Retrieve ranked source passages and graph facts for ``query``."""
        kwargs.setdefault("seeds", self._tiers.get("seeds", "synonyms"))
        kwargs.setdefault("traversal", self._tiers.get("traversal", "bfs"))
        kwargs.setdefault("rerank", self._tiers.get("rerank", "off"))
        kwargs.setdefault("schema", self._schema)
        return await _retrieve(self._store, self._ns, query, **kwargs)

    async def search(self, query: str, **kwargs: Any) -> list[SearchHit]:
        """Search entities and/or passages in the current namespace."""
        return await _search(self._store, self._ns, query, **kwargs)

    async def neighbors(self, entity_id: str, **kwargs: Any) -> list[NeighborEntry]:
        """Return neighboring entities and connecting edges for ``entity_id``."""
        return await _neighbors(self._store, self._ns, entity_id, **kwargs)

    async def shortest_path(self, source: str, target: str, **kwargs: Any) -> PathResult | None:
        """Return the shortest path between ``source`` and ``target`` entities."""
        return await _shortest_path(self._store, self._ns, source, target, **kwargs)

    async def check_answerable(self, query: str, **kwargs: Any) -> AnswerabilityReport:
        """Evaluate whether ``query`` is answerable from the current namespace."""
        return await _check_answerable(self._store, self._ns, query, **kwargs)

    def check_citations(
        self,
        answer: str,
        retrieval_result: RetrievalResult | Sequence[Any],
        **kwargs: Any,
    ) -> CitationReport:
        """Verify inline citations in ``answer`` against ``retrieval_result``."""
        evidence = retrieval_result.items if isinstance(retrieval_result, RetrievalResult) else retrieval_result
        return _check_citations(answer, evidence, **kwargs)

    async def diff(
        self,
        since: str | int | float | datetime,
        until: str | int | float | datetime | None = None,
        **kwargs: Any,
    ) -> GraphDiffResult:
        """Compute added, modified, and retired graph elements in ``[since, until]``."""
        return await graph_diff(self._store, self._ns, since, until=until, **kwargs)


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
        self.insert = _SyncResourceProxy(self._client.insert, self._run)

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
        return self._run(self._client.run_cypher(query, params, timeout=timeout, max_rows=max_rows))

    def retrieve(self, query: str, **kwargs: Any) -> RetrievalResult:
        return self._run(self._client.retrieve(query, **kwargs))

    def search(self, query: str, **kwargs: Any) -> list[SearchHit]:
        return self._run(self._client.search(query, **kwargs))

    def neighbors(self, entity_id: str, **kwargs: Any) -> list[NeighborEntry]:
        return self._run(self._client.neighbors(entity_id, **kwargs))

    def shortest_path(self, source: str, target: str, **kwargs: Any) -> PathResult | None:
        return self._run(self._client.shortest_path(source, target, **kwargs))

    def check_answerable(self, query: str, **kwargs: Any) -> AnswerabilityReport:
        return self._run(self._client.check_answerable(query, **kwargs))

    def check_citations(
        self,
        answer: str,
        retrieval_result: RetrievalResult,
        **kwargs: Any,
    ) -> CitationReport:
        return self._client.check_citations(answer, retrieval_result, **kwargs)

    def diff(
        self,
        since: str | int | float | datetime,
        until: str | int | float | datetime | None = None,
        **kwargs: Any,
    ) -> GraphDiffResult:
        return self._run(self._client.diff(since, until=until, **kwargs))


__all__ = ["SyncTigerMem", "TigerMem"]
