"""Real TigerGraph Savanna Cloud GraphStore implementation.

Uses the fixed generic schema (TMNode + TMEdge with DISCRIMINATOR edge_key)
and installed parameterized GSQL queries from `gsql/`.

Key properties:
- `AUTO_COMMIT = True`: TigerGraph RESTPP does not expose interactive SQL transactions.
- `transaction()`: buffers pure upserts and flushes them as an atomic RESTPP batch on
  clean exit; discards the buffer on exception.
- `run_cypher()`: executes read-only openCypher with write-clause guard, timeout, and row cap.
- Strict secret redaction on every HTTP error path via `TigerGraphHTTPClient`.
"""

from __future__ import annotations

import asyncio
from collections.abc import AsyncIterator, Iterable, Mapping, Sequence
from contextlib import asynccontextmanager
from typing import Any

from tigermem.stores._docrows import (
    StoreError,
    assert_read_only_cypher,
    decode_doc,
    edge_key,
    encode_doc,
    match_props,
    node_pk,
    parse_node_pk,
)
from tigermem.stores._tg_http import TigerGraphHTTPClient, TigerGraphHTTPConfig

_DEFAULT_BATCH_SIZE = 500
_TIGERVECTOR_MARKERS = (
    "tm_vector_search",
    "vectordistance",
    "vectorsearch",
    "embedding",
    "unknown attribute",
    "attribute does not exist",
    "not installed",
)


def _validate_vector(vec: Sequence[float], *, field: str = "embedding") -> list[float]:
    if not isinstance(vec, Sequence) or isinstance(vec, (str, bytes)):
        raise StoreError(
            f"{field} must be a non-empty sequence of numbers.",
            code="invalid_input",
        )
    out = [float(x) for x in vec]
    if not out:
        raise StoreError(
            f"{field} must not be empty.",
            code="invalid_input",
        )
    return out


def _is_tigervector_config_error(exc: StoreError) -> bool:
    if exc.code == "database_not_found":
        return True
    msg = str(exc).lower()
    return any(marker in msg for marker in _TIGERVECTOR_MARKERS)


def _tg_vertex_payload(
    ns: str,
    label: str,
    node_id: str,
    props: dict[str, Any] | None,
    extra_label: str | None = None,
) -> dict[str, Any]:
    return {
        "ns": {"value": ns},
        "label": {"value": label},
        "extra_label": {"value": extra_label or ""},
        "node_id": {"value": node_id},
        "doc": {"value": encode_doc(props, field="props")},
    }


def _tg_edge_payload(
    ns: str,
    edge_type: str,
    edge_id: str,
    revision: int,
    is_current: bool,
    from_label: str,
    to_label: str,
    props: dict[str, Any] | None,
) -> dict[str, Any]:
    ek = edge_key(edge_id, revision)
    return {
        "edge_key": {"value": ek},
        "ns": {"value": ns},
        "edge_type": {"value": edge_type},
        "edge_id": {"value": edge_id},
        "revision": {"value": int(revision)},
        "is_current": {"value": bool(is_current)},
        "from_label": {"value": from_label},
        "to_label": {"value": to_label},
        "doc": {"value": encode_doc(props, field="props")},
    }


def _decode_tg_node(item: dict[str, Any]) -> dict[str, Any]:
    attrs = item.get("attributes", item)
    pk = str(item.get("v_id") or attrs.get("pk") or "")
    ns = str(attrs.get("ns") or "")
    label = str(attrs.get("label") or "")
    node_id = str(attrs.get("node_id") or "")
    if pk and (not ns or not label or not node_id):
        ns, label, node_id = parse_node_pk(pk)
    extra = attrs.get("extra_label") or None
    if extra == "":
        extra = None
    doc = decode_doc(attrs.get("doc"), context=f"TMNode({pk or node_id})")
    return {
        "pk": pk or node_pk(ns, label, node_id),
        "ns": ns,
        "label": label,
        "extra_label": extra,
        "id": node_id,
        "properties": doc,
    }


def _split_tg_pk(pk: str) -> tuple[str, str, str]:
    if "\x1f" in pk:
        return parse_node_pk(pk)
    parts = pk.split(",", 2)
    if len(parts) == 3:
        return parts[0], parts[1], parts[2]
    return "", "", pk


def _decode_tg_edge(item: dict[str, Any]) -> dict[str, Any]:
    attrs = item.get("attributes", item)
    ek = str(attrs.get("edge_key") or item.get("discriminator") or "")
    # GSQL query output uses from_id/to_id; direct RESTPP edge reads use v_id1/v_id2.
    from_pk = str(item.get("from_id") or item.get("v_id1") or "")
    to_pk = str(item.get("to_id") or item.get("v_id2") or "")
    from_ns, from_label_pk, from_id = _split_tg_pk(from_pk) if from_pk else ("", "", "")
    _, to_label_pk, to_id = _split_tg_pk(to_pk) if to_pk else ("", "", "")
    ns = str(attrs.get("ns") or from_ns)
    from_label = str(attrs.get("from_label") or from_label_pk)
    to_label = str(attrs.get("to_label") or to_label_pk)
    edge_id = str(attrs.get("edge_id") or "")
    revision = int(attrs.get("revision") or 1)
    is_current = bool(attrs.get("is_current", False))
    doc = decode_doc(attrs.get("doc"), context=f"TMEdge({ek or edge_id})")
    return {
        "edge_key": ek or edge_key(edge_id, revision),
        "ns": ns,
        "type": str(attrs.get("edge_type") or ""),
        "id": edge_id,
        "revision": revision,
        "is_current": is_current,
        "from_label": from_label,
        "from_id": from_id or str(attrs.get("from_id") or ""),
        "to_label": to_label,
        "to_id": to_id or str(attrs.get("to_id") or ""),
        "properties": doc,
    }


def _extract_result_list(resp: dict[str, Any], key: str) -> list[dict[str, Any]]:
    results = resp.get("results")
    if isinstance(results, list):
        for entry in results:
            if isinstance(entry, dict) and key in entry and isinstance(entry[key], list):
                return entry[key]
    return []


def _extract_result_value(resp: dict[str, Any], key: str, default: Any = None) -> Any:
    results = resp.get("results")
    if isinstance(results, list):
        for entry in results:
            if isinstance(entry, dict) and key in entry:
                return entry[key]
    return default


def _chunked(items: list[Any], size: int) -> Iterable[list[Any]]:
    for i in range(0, len(items), size):
        yield items[i : i + size]


class TigerGraphStore:
    """TigerGraph Savanna Cloud implementation of GraphStore / GraphPrimitives."""

    AUTO_COMMIT = True

    def __init__(
        self,
        host: str,
        graph: str = "tigermem",
        *,
        token: str | None = None,
        secret: str | None = None,
        port: int | None = None,
        timeout: float = 30.0,
        max_retries: int = 3,
        verify_ssl: bool = True,
        allow_http: bool = False,
        batch_size: int = _DEFAULT_BATCH_SIZE,
    ) -> None:
        self._config = TigerGraphHTTPConfig(
            host=host,
            graph=graph,
            token=token,
            secret=secret,
            port=port,
            timeout=timeout,
            max_retries=max_retries,
            verify_ssl=verify_ssl,
            allow_http=allow_http,
        )
        self._http = TigerGraphHTTPClient(self._config)
        self._batch_size = max(1, int(batch_size))
        self._closed = False
        self._tx_active = False
        self._tx_vertices: dict[str, dict[str, Any]] = {}
        self._tx_edges: list[tuple[str, str, dict[str, Any]]] = []

    def _ensure_open(self) -> None:
        if self._closed:
            raise StoreError(
                "TigerGraphStore is closed.",
                code="store_closed",
                hint="Create a new store instance before issuing operations.",
            )

    def _flush_payload(
        self,
        vertices: dict[str, dict[str, Any]],
        edges: list[tuple[str, str, dict[str, Any]]],
    ) -> None:
        if not vertices and not edges:
            return
        batches: list[dict[str, dict[str, dict[str, dict[str, Any]]]]] = []
        for from_pk, to_pk, attrs in edges:
            placed = False
            for edge_map in batches:
                targets = edge_map.get(from_pk, {}).get("TMEdge", {}).get("TMNode", {})
                if to_pk not in targets:
                    edge_map.setdefault(from_pk, {}).setdefault("TMEdge", {}).setdefault("TMNode", {})[to_pk] = attrs
                    placed = True
                    break
            if not placed:
                batches.append({from_pk: {"TMEdge": {"TMNode": {to_pk: attrs}}}})
        if vertices:
            payload: dict[str, Any] = {"vertices": {"TMNode": vertices}}
            if batches:
                payload["edges"] = {"TMNode": batches[0]}
                batches = batches[1:]
            self._http.upsert_graph(payload, atomic=True, ack="all")
        for edge_map in batches:
            self._http.upsert_graph({"edges": {"TMNode": edge_map}}, atomic=True, ack="all")

    async def initialize(self) -> None:
        self._ensure_open()
        await asyncio.to_thread(self._http.restpp_echo)
        # Probe installed schema version query to surface missing schema early.
        resp = await asyncio.to_thread(self._http.run_query, "tm_schema_version")
        version = _extract_result_value(resp, "schema_version")
        if version is None:
            raise StoreError(
                "TigerMem GSQL queries are not installed on the target graph.",
                code="schema_outdated",
                hint="Install gsql/schema.gsql and gsql/queries/*.gsql before calling initialize().",
            )

    async def close(self) -> None:
        if self._closed:
            return
        self._tx_vertices.clear()
        self._tx_edges.clear()
        self._tx_active = False
        self._closed = True

    @asynccontextmanager
    async def transaction(self) -> AsyncIterator[None]:
        """Buffer pure upserts and flush atomically on clean exit."""
        self._ensure_open()
        nested = self._tx_active
        if not nested:
            self._tx_active = True
            self._tx_vertices = {}
            self._tx_edges = []
        try:
            yield
        except BaseException:
            if not nested:
                self._tx_vertices.clear()
                self._tx_edges.clear()
                self._tx_active = False
            raise
        else:
            if not nested:
                vertices = dict(self._tx_vertices)
                edges = list(self._tx_edges)
                self._tx_vertices.clear()
                self._tx_edges.clear()
                self._tx_active = False
                if vertices or edges:
                    await asyncio.to_thread(self._flush_payload, vertices, edges)

    # ------------------------------------------------------------------
    # Node primitives
    # ------------------------------------------------------------------

    async def get_node(self, ns: str, label: str, node_id: str) -> dict[str, Any] | None:
        self._ensure_open()
        pk = node_pk(ns, label, node_id)
        if self._tx_active and pk in self._tx_vertices:
            attrs = self._tx_vertices[pk]
            return _decode_tg_node({"v_id": pk, "attributes": {k: v["value"] for k, v in attrs.items()}})
        raw = await asyncio.to_thread(self._http.get_vertex, "TMNode", pk)
        if raw is None:
            return None
        return _decode_tg_node(raw)

    async def node_exists(self, ns: str, label: str, node_id: str) -> bool:
        return (await self.get_node(ns, label, node_id)) is not None

    @asynccontextmanager
    async def lock_node(self, ns: str, label: str, node_id: str) -> AsyncIterator[None]:
        self._ensure_open()
        _ = node_pk(ns, label, node_id)
        await asyncio.sleep(0)
        yield

    async def upsert_node(
        self,
        ns: str,
        label: str,
        node_id: str,
        props: dict[str, Any] | None = None,
        *,
        extra_label: str | None = None,
    ) -> dict[str, Any]:
        self._ensure_open()
        pk = node_pk(ns, label, node_id)
        attrs = _tg_vertex_payload(ns, label, node_id, props, extra_label=extra_label)
        if self._tx_active:
            self._tx_vertices[pk] = attrs
        else:
            await asyncio.to_thread(self._flush_payload, {pk: attrs}, [])
        return {
            "pk": pk,
            "ns": ns,
            "label": label,
            "extra_label": extra_label or None,
            "id": node_id,
            "properties": decode_doc(attrs["doc"]["value"], context=f"TMNode({pk})"),
        }

    async def upsert_nodes(self, ns: str, nodes: Iterable[dict[str, Any]]) -> int:
        self._ensure_open()
        items: list[tuple[str, dict[str, Any]]] = []
        for item in nodes:
            label = str(item["label"])
            node_id = str(item["id"])
            extra = item.get("extra_label")
            props = item.get("props", item.get("properties"))
            pk = node_pk(ns, label, node_id)
            items.append((pk, _tg_vertex_payload(ns, label, node_id, props, extra_label=extra)))
        if not items:
            return 0
        if self._tx_active:
            for pk, attrs in items:
                self._tx_vertices[pk] = attrs
        else:
            for chunk in _chunked(items, self._batch_size):
                await asyncio.to_thread(self._flush_payload, dict(chunk), [])
        return len(items)

    async def remove_node_label(self, ns: str, label: str, node_id: str, extra_label: str) -> bool:
        self._ensure_open()
        existing = await self.get_node(ns, label, node_id)
        if not existing or existing.get("extra_label") != extra_label:
            return False
        await self.upsert_node(
            ns,
            existing["label"],
            existing["id"],
            existing["properties"],
            extra_label="",
        )
        return True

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
        self._ensure_open()
        if limit <= 0:
            return []
        params: dict[str, Any] = {
            "ns_filter": ns,
            "label_filter": label or "",
            "id_gt": id_gt or "",
            "skip_n": max(0, int(skip)),
            "limit_n": max(1, int(limit)),
        }
        resp = await asyncio.to_thread(self._http.run_query, "tm_match_nodes", params)
        raw_nodes = _extract_result_list(resp, "nodes")
        out: list[dict[str, Any]] = []
        for raw in raw_nodes:
            node = _decode_tg_node(raw)
            if match_props(node["properties"], where):
                out.append(node)
        return out[:limit]

    async def count_nodes_in_ns(self, ns: str, label: str | None = None) -> int:
        self._ensure_open()
        resp = await asyncio.to_thread(
            self._http.run_query,
            "tm_count_nodes",
            {"ns_filter": ns, "label_filter": label or ""},
        )
        return int(_extract_result_value(resp, "cnt", _extract_result_value(resp, "count", 0)))

    async def count_nodes_by_ns(self, label: str | None = None) -> dict[str, int]:
        self._ensure_open()
        resp = await asyncio.to_thread(
            self._http.run_query,
            "tm_count_nodes",
            {"ns_filter": "", "label_filter": label or ""},
        )
        by_ns = _extract_result_value(resp, "by_ns", {})
        return {str(k): int(v) for k, v in by_ns.items()} if isinstance(by_ns, dict) else {}

    async def delete_node(self, ns: str, label: str, node_id: str) -> bool:
        self._ensure_open()
        pk = node_pk(ns, label, node_id)
        resp = await asyncio.to_thread(
            self._http.run_query,
            "tm_delete_nodes_batch",
            {"pks": [pk]},
        )
        return int(_extract_result_value(resp, "deleted", 0)) > 0

    async def delete_nodes(self, ns: str, label: str, node_ids: Iterable[str]) -> int:
        self._ensure_open()
        pks = [node_pk(ns, label, nid) for nid in node_ids]
        if not pks:
            return 0
        total = 0
        for chunk in _chunked(pks, self._batch_size):
            resp = await asyncio.to_thread(
                self._http.run_query,
                "tm_delete_nodes_batch",
                {"pks": chunk},
            )
            total += int(_extract_result_value(resp, "deleted", 0))
        return total

    async def delete_nodes_by(
        self,
        ns: str,
        label: str | None = None,
        *,
        where: dict[str, Any] | None = None,
    ) -> int:
        self._ensure_open()
        nodes = await self.match_nodes(ns, label=label, where=where, limit=100_000)
        if not nodes:
            return 0
        pks = [n["pk"] for n in nodes]
        total = 0
        for chunk in _chunked(pks, self._batch_size):
            resp = await asyncio.to_thread(
                self._http.run_query,
                "tm_delete_nodes_batch",
                {"pks": chunk},
            )
            total += int(_extract_result_value(resp, "deleted", 0))
        return total

    # ------------------------------------------------------------------
    # Edge primitives
    # ------------------------------------------------------------------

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
        self._ensure_open()
        from_pk = node_pk(ns, from_label, from_id)
        to_pk = node_pk(ns, to_label, to_id)
        attrs = _tg_edge_payload(ns, edge_type, edge_id, revision, is_current, from_label, to_label, props)
        payload_edges: list[tuple[str, str, dict[str, Any]]] = []
        if is_current:
            prior = await self.list_edge_versions(ns, edge_id)
            for v in prior:
                if v.get("is_current") and int(v["revision"]) != int(revision):
                    old_from_pk = node_pk(ns, str(v["from_label"]), str(v["from_id"]))
                    old_to_pk = node_pk(ns, str(v["to_label"]), str(v["to_id"]))
                    old_attrs = _tg_edge_payload(
                        ns,
                        str(v["type"]),
                        str(v["id"]),
                        int(v["revision"]),
                        False,
                        str(v["from_label"]),
                        str(v["to_label"]),
                        v.get("properties"),
                    )
                    payload_edges.append((old_from_pk, old_to_pk, old_attrs))
        payload_edges.append((from_pk, to_pk, attrs))
        if self._tx_active:
            self._tx_edges.extend(payload_edges)
        else:
            await asyncio.to_thread(self._flush_payload, {}, payload_edges)
        return {
            "edge_key": attrs["edge_key"]["value"],
            "ns": ns,
            "type": edge_type,
            "id": edge_id,
            "revision": int(revision),
            "is_current": bool(is_current),
            "from_label": from_label,
            "from_id": from_id,
            "to_label": to_label,
            "to_id": to_id,
            "properties": decode_doc(attrs["doc"]["value"], context=f"TMEdge({attrs['edge_key']['value']})"),
        }

    async def create_edges(self, ns: str, edges: Iterable[dict[str, Any]]) -> int:
        self._ensure_open()
        payload_edges: list[tuple[str, str, dict[str, Any]]] = []
        for e in edges:
            from_label = str(e["from_label"])
            from_id = str(e["from_id"])
            to_label = str(e["to_label"])
            to_id = str(e["to_id"])
            from_pk = node_pk(ns, from_label, from_id)
            to_pk = node_pk(ns, to_label, to_id)
            attrs = _tg_edge_payload(
                ns,
                str(e["type"]),
                str(e["id"]),
                int(e.get("revision", 1)),
                bool(e.get("is_current", True)),
                from_label,
                to_label,
                e.get("props", e.get("properties")),
            )
            payload_edges.append((from_pk, to_pk, attrs))
        if not payload_edges:
            return 0
        if self._tx_active:
            self._tx_edges.extend(payload_edges)
        else:
            for chunk in _chunked(payload_edges, self._batch_size):
                await asyncio.to_thread(self._flush_payload, {}, chunk)
        return len(payload_edges)

    async def get_current_edge(self, ns: str, edge_id: str) -> dict[str, Any] | None:
        self._ensure_open()
        versions = await self.list_edge_versions(ns, edge_id)
        current = [v for v in versions if v["is_current"]]
        if not current:
            return None
        current.sort(key=lambda v: v["revision"], reverse=True)
        return current[0]

    async def list_edge_versions(self, ns: str, edge_id: str) -> list[dict[str, Any]]:
        self._ensure_open()
        resp = await asyncio.to_thread(
            self._http.run_query,
            "tm_get_edge_versions",
            {"ns_filter": ns, "target_edge_id": edge_id},
        )
        raw_versions = _extract_result_list(resp, "versions")
        decoded = [_decode_tg_edge(r) for r in raw_versions]
        decoded.sort(key=lambda v: v["revision"])
        return decoded

    async def update_current_edge(
        self,
        ns: str,
        edge_id: str,
        props: dict[str, Any],
        *,
        is_current: bool | None = None,
    ) -> dict[str, Any] | None:
        self._ensure_open()
        current = await self.get_current_edge(ns, edge_id)
        if current is None:
            return None
        merged = dict(current["properties"])
        merged.update(props)
        new_current = current["is_current"] if is_current is None else bool(is_current)
        return await self.create_edge(
            ns,
            current["type"],
            current["id"],
            current["from_label"],
            current["from_id"],
            current["to_label"],
            current["to_id"],
            merged,
            revision=current["revision"],
            is_current=new_current,
        )

    async def delete_edges(
        self,
        ns: str,
        edge_id: str,
        *,
        revisions: Iterable[int] | None = None,
    ) -> int:
        self._ensure_open()
        rev_list = [int(r) for r in revisions] if revisions is not None else []
        resp = await asyncio.to_thread(
            self._http.run_query,
            "tm_delete_edges_by_id",
            {"ns_filter": ns, "target_edge_id": edge_id, "revisions": rev_list},
        )
        return int(_extract_result_value(resp, "deleted", 0))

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
        self._ensure_open()
        if limit <= 0:
            return []
        if from_id and from_label:
            from_pk = node_pk(ns, from_label, from_id)
            raw_edges = await asyncio.to_thread(self._http.get_edges_from, "TMNode", from_pk, "TMEdge")
            out: list[dict[str, Any]] = []
            skipped = 0
            for raw in raw_edges:
                edge = _decode_tg_edge(raw)
                if edge["ns"] != ns:
                    continue
                if to_label and edge["to_label"] != to_label:
                    continue
                if edge_type and edge["type"] != edge_type:
                    continue
                if to_id and edge["to_id"] != to_id:
                    continue
                if current_only and not edge["is_current"]:
                    continue
                if id_gt and edge["id"] <= id_gt:
                    continue
                if not match_props(edge["properties"], where):
                    continue
                if skipped < skip:
                    skipped += 1
                    continue
                out.append(edge)
                if len(out) >= limit:
                    break
            return out
        params: dict[str, Any] = {
            "ns_filter": ns,
            "from_label": from_label or "",
            "to_label": to_label or "",
            "edge_type": edge_type or "",
            "from_id": from_id or "",
            "to_id": to_id or "",
            "current_only": bool(current_only),
            "id_gt": id_gt or "",
            "skip_n": 0,
            "limit_n": max(1, int(skip) + int(limit) + (1000 if where else 0)),
        }
        resp = await asyncio.to_thread(self._http.run_query, "tm_match_edges", params)
        raw_edges = _extract_result_list(resp, "edges")
        out: list[dict[str, Any]] = []
        skipped = 0
        for raw in raw_edges:
            edge = _decode_tg_edge(raw)
            if not match_props(edge["properties"], where):
                continue
            if skipped < skip:
                skipped += 1
                continue
            out.append(edge)
            if len(out) >= limit:
                break
        return out

    async def count_edges_by_ns(self, *, current_only: bool = True) -> dict[str, int]:
        self._ensure_open()
        resp = await asyncio.to_thread(
            self._http.run_query,
            "tm_count_edge_versions",
            {"ns_filter": "", "current_only": bool(current_only)},
        )
        by_ns = _extract_result_value(resp, "by_ns", {})
        return {str(k): int(v) for k, v in by_ns.items()} if isinstance(by_ns, dict) else {}

    async def count_edge_versions_in_ns(self, ns: str) -> int:
        self._ensure_open()
        resp = await asyncio.to_thread(
            self._http.run_query,
            "tm_count_edge_versions",
            {"ns_filter": ns, "current_only": False},
        )
        return int(_extract_result_value(resp, "cnt", _extract_result_value(resp, "count", 0)))

    async def child_nodes(
        self,
        ns: str,
        from_label: str,
        from_id: str,
        *,
        edge_type: str | None = None,
        current_only: bool = True,
    ) -> list[dict[str, Any]]:
        self._ensure_open()
        edges = await self.match_edges(
            ns,
            from_label=from_label,
            from_id=from_id,
            edge_type=edge_type,
            current_only=current_only,
            limit=10_000,
        )
        seen: set[tuple[str, str]] = set()
        children: list[dict[str, Any]] = []
        for edge in edges:
            key = (edge["to_label"], edge["to_id"])
            if key in seen:
                continue
            seen.add(key)
            node = await self.get_node(ns, edge["to_label"], edge["to_id"])
            if node is not None:
                children.append(node)
        children.sort(key=lambda n: n["id"])
        return children

    async def delete_edges_touching_by_type(
        self,
        ns: str,
        node_id: str,
        edge_type: str,
        *,
        label: str | None = None,
    ) -> int:
        self._ensure_open()
        resp = await asyncio.to_thread(
            self._http.run_query,
            "tm_delete_edges_touching",
            {
                "ns_filter": ns,
                "target_node_id": node_id,
                "edge_type": edge_type,
                "target_label": label or "",
            },
        )
        return int(_extract_result_value(resp, "deleted", 0))

    async def run_cypher(
        self,
        query: str,
        params: dict[str, Any] | None = None,
        *,
        timeout: float | None = None,
        max_rows: int = 1000,
    ) -> list[dict[str, Any]]:
        self._ensure_open()
        assert_read_only_cypher(query)
        resp = await asyncio.to_thread(
            self._http.run_cypher,
            query,
            params,
            timeout=timeout,
        )
        results = resp.get("results")
        rows = (
            [r if isinstance(r, dict) else {"value": r} for r in results]
            if isinstance(results, list)
            else ([results] if isinstance(results, dict) else [])
        )
        return rows[: max(0, int(max_rows))]

    # ------------------------------------------------------------------
    # Optional TigerVector HNSW integration (046.2 / 046.3)
    # ------------------------------------------------------------------

    async def upsert_embeddings(
        self,
        ns: str,
        embeddings: Mapping[str, Sequence[float]] | Iterable[tuple[str, Sequence[float]]] | Iterable[dict[str, Any]],
        *,
        label: str = "Entity",
        embedding_attr: str = "embedding",
    ) -> int:
        """Batch-sync node embeddings to TigerVector via RESTPP vertex upsert.

        Raises coded ``StoreError`` (``tigervector_not_configured``) if the graph
        schema does not have the opt-in embedding attribute configured.
        """
        self._ensure_open()
        attr = (embedding_attr or "").strip()
        if not attr:
            raise StoreError("embedding_attr must be a non-empty attribute name.", code="invalid_input")

        items: list[tuple[str, str, list[float]]] = []
        if isinstance(embeddings, Mapping):
            for node_id, vec in embeddings.items():
                items.append((label, str(node_id), _validate_vector(vec)))
        else:
            for entry in embeddings:
                if isinstance(entry, dict):
                    item_label = str(entry.get("label") or label)
                    item_id = str(entry["id"])
                    vec = _validate_vector(entry["embedding"])
                    items.append((item_label, item_id, vec))
                elif isinstance(entry, tuple) and len(entry) == 2:
                    items.append((label, str(entry[0]), _validate_vector(entry[1])))
                else:
                    raise StoreError(
                        "Each embedding entry must be a (node_id, vector) tuple or dict with 'id' and 'embedding'.",
                        code="invalid_input",
                    )

        if not items:
            return 0

        expected_dim = len(items[0][2])
        for _, node_id, vec in items:
            if len(vec) != expected_dim:
                raise StoreError(
                    f"Embedding dimension mismatch for {node_id!r}: expected {expected_dim}, got {len(vec)}.",
                    code="invalid_input",
                )

        for chunk in _chunked(items, self._batch_size):
            vertices = {node_pk(ns, item_label, node_id): {attr: {"value": vec}} for item_label, node_id, vec in chunk}
            try:
                await asyncio.to_thread(
                    self._http.upsert_graph,
                    {"vertices": {"TMNode": vertices}},
                    atomic=True,
                    ack="all",
                )
            except StoreError as exc:
                if _is_tigervector_config_error(exc):
                    raise StoreError(
                        f"TigerVector embedding attribute {attr!r} is not configured on TMNode.",
                        code="tigervector_not_configured",
                        hint=(
                            f"Run ALTER GRAPH to add EMBEDDING {attr} "
                            '(DIMENSION=..., INDEX_TYPE="HNSW", METRIC="COSINE") to TMNode.'
                        ),
                    ) from None
                raise
        return len(items)

    async def vector_search(
        self,
        ns: str,
        query_vec: Sequence[float],
        *,
        top_k: int = 20,
        expand_depth: int = 1,
        max_neighbors: int = 100,
        current_only: bool = True,
        edge_types: Sequence[str] | None = None,
    ) -> list[dict[str, Any]]:
        """Run TigerVector HNSW hybrid seeding via installed ``tm_vector_search`` GSQL query.

        Raises coded ``StoreError`` (``tigervector_not_configured``) if the query
        or embedding attribute is not installed on the target graph.
        """
        self._ensure_open()
        vec = _validate_vector(query_vec, field="query_vec")
        params: dict[str, Any] = {
            "ns_val": ns,
            "query_vec": vec,
            "top_k": max(1, int(top_k)),
            "expand_depth": max(0, int(expand_depth)),
            "max_neighbors": max(0, int(max_neighbors)),
            "current_only": bool(current_only),
            "edge_types": list(edge_types) if edge_types else [],
        }
        try:
            resp = await asyncio.to_thread(self._http.run_query, "tm_vector_search", params)
        except StoreError as exc:
            if _is_tigervector_config_error(exc):
                raise StoreError(
                    "TigerVector query 'tm_vector_search' is not configured on the target graph.",
                    code="tigervector_not_configured",
                    hint=(
                        "ALTER GRAPH to add the EMBEDDING attribute on TMNode and "
                        "install gsql/queries/tm_vector_search.gsql."
                    ),
                ) from None
            raise

        raw_seeds = _extract_result_list(resp, "seeds")
        out: list[dict[str, Any]] = []
        for entry in raw_seeds:
            node_id = str(entry.get("node_id") or "")
            out.append(
                {
                    "node_id": node_id,
                    "label": str(entry.get("label") or ""),
                    "score": float(entry.get("score") or 0.0),
                    "hop": int(entry.get("hop") or 0),
                    "properties": decode_doc(entry.get("doc"), context=f"TMNode({node_id})"),
                }
            )
        return out
