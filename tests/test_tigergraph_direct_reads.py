"""Unit tests for the TigerGraphStore direct-read optimization (no network)."""

from __future__ import annotations

import asyncio
import unittest
from typing import Any

from tigermem.stores._docrows import StoreError, TransientError
from tigermem.stores._tg_http import TigerGraphHTTPConfig
from tigermem.stores.tigergraph import (
    TigerGraphStore,
    _decode_tg_edge,
)


class _StubHTTP:
    """Minimal stub for TigerGraphHTTPClient used by TigerGraphStore."""

    def __init__(self) -> None:
        self.config = TigerGraphHTTPConfig(host="https://example.invalid", graph="tigermem")
        self.calls: list[tuple[str, tuple[Any, ...], dict[str, Any]]] = []
        self.vertex_result: dict[str, Any] | None = None
        self.edges_result: list[dict[str, Any]] = []
        self.query_results: dict[str, dict[str, Any]] = {}
        self.raise_on: dict[str, Exception] = {}

    def _record(self, name: str, *args: Any, **kwargs: Any) -> None:
        self.calls.append((name, args, kwargs))

    def get_vertex(self, vertex_type: str, vertex_id: str, *, timeout: float | None = None) -> dict[str, Any] | None:
        self._record("get_vertex", vertex_type, vertex_id, timeout=timeout)
        if "get_vertex" in self.raise_on:
            raise self.raise_on["get_vertex"]
        return self.vertex_result

    def get_edges_from(
        self, vertex_type: str, vertex_id: str, edge_type: str = "TMEdge", *, timeout: float | None = None
    ) -> list[dict[str, Any]]:
        self._record("get_edges_from", vertex_type, vertex_id, edge_type, timeout=timeout)
        if "get_edges_from" in self.raise_on:
            raise self.raise_on["get_edges_from"]
        return list(self.edges_result)

    def run_query(
        self, query_name: str, params: dict[str, Any] | None = None, *, timeout: float | None = None
    ) -> dict[str, Any]:
        self._record("run_query", query_name, params, timeout=timeout)
        if "run_query" in self.raise_on:
            raise self.raise_on["run_query"]
        if query_name in self.raise_on:
            raise self.raise_on[query_name]
        return self.query_results.get(query_name, {"error": False, "results": []})

    # Unused by these tests but present to be safe if touched
    def restpp_echo(self) -> dict[str, Any]:
        return {"error": False}

    def upsert_graph(self, *a: Any, **k: Any) -> dict[str, Any]:
        self._record("upsert_graph", *a, **k)
        return {"error": False}


def _make_store(stub: _StubHTTP) -> TigerGraphStore:
    # Bypass __init__'s real HTTP client construction.
    store = TigerGraphStore.__new__(TigerGraphStore)
    store._config = stub.config
    store._http = stub  # type: ignore[assignment]
    store._batch_size = 500
    store._closed = False
    store._tx_active = False
    store._tx_vertices = {}
    store._tx_edges = []
    return store


class DecodeEdgeTests(unittest.TestCase):
    def test_decode_gsql_endpoint_fields(self) -> None:
        raw = {
            "from_id": "ns1\x1fEntity\x1fperson:ada",
            "to_id": "ns1\x1fEntity\x1forg:tg",
            "attributes": {
                "edge_key": "rel:1\x1f2",
                "ns": "ns1",
                "edge_type": "WORKS_AT",
                "edge_id": "rel:1",
                "revision": 2,
                "is_current": True,
                "from_label": "Entity",
                "to_label": "Entity",
                "doc": '{"role":"eng"}',
            },
        }
        edge = _decode_tg_edge(raw)
        self.assertEqual(edge["edge_key"], "rel:1\x1f2")
        self.assertEqual(edge["ns"], "ns1")
        self.assertEqual(edge["type"], "WORKS_AT")
        self.assertEqual(edge["id"], "rel:1")
        self.assertEqual(edge["revision"], 2)
        self.assertTrue(edge["is_current"])
        self.assertEqual(edge["from_label"], "Entity")
        self.assertEqual(edge["from_id"], "person:ada")
        self.assertEqual(edge["to_label"], "Entity")
        self.assertEqual(edge["to_id"], "org:tg")
        self.assertEqual(edge["properties"], {"role": "eng"})

    def test_decode_restpp_endpoint_fields_v_id1_v_id2(self) -> None:
        raw = {
            "v_id1": "ns2\x1fPerson\x1falice",
            "v_id2": "ns2\x1fCompany\x1facme",
            "attributes": {
                "edge_key": "e9\x1f1",
                "ns": "ns2",
                "edge_type": "EMPLOYED_BY",
                "edge_id": "e9",
                "revision": 1,
                "is_current": False,
                "from_label": "Person",
                "to_label": "Company",
                "doc": "{}",
            },
        }
        edge = _decode_tg_edge(raw)
        self.assertEqual(edge["from_id"], "alice")
        self.assertEqual(edge["to_id"], "acme")
        self.assertEqual(edge["from_label"], "Person")
        self.assertEqual(edge["to_label"], "Company")
        self.assertFalse(edge["is_current"])

    def test_decode_restpp_fields_with_namespaced_pk_fallback(self) -> None:
        # No explicit ns/from_label/to_label in attributes -> should fall back to PK split.
        raw = {
            "v_id1": "myns,Entity,person:ada",
            "v_id2": "myns,Org,org:tg",
            "attributes": {
                "edge_key": "r1\x1f1",
                "edge_type": "KNOWS",
                "edge_id": "r1",
                "revision": 1,
                "is_current": True,
                "doc": "{}",
            },
        }
        edge = _decode_tg_edge(raw)
        self.assertEqual(edge["ns"], "myns")
        self.assertEqual(edge["from_label"], "Entity")
        self.assertEqual(edge["from_id"], "person:ada")
        self.assertEqual(edge["to_label"], "Org")
        self.assertEqual(edge["to_id"], "org:tg")

    def test_decode_gsql_prefers_from_id_over_v_id1(self) -> None:
        # Both present (shouldn't happen, but be deterministic) - from_id wins.
        raw = {
            "from_id": "ns\x1fA\x1fa1",
            "v_id1": "ns\x1fA\x1fWRONG",
            "to_id": "ns\x1fB\x1fb1",
            "v_id2": "ns\x1fB\x1fWRONG",
            "attributes": {
                "edge_key": "e\x1f1",
                "edge_type": "T",
                "edge_id": "e",
                "revision": 1,
                "is_current": True,
                "doc": "{}",
            },
        }
        edge = _decode_tg_edge(raw)
        self.assertEqual(edge["from_id"], "a1")
        self.assertEqual(edge["to_id"], "b1")

    def test_decode_edge_missing_doc_defaults_empty(self) -> None:
        raw = {
            "v_id1": "ns\x1fA\x1fa1",
            "v_id2": "ns\x1fB\x1fb1",
            "attributes": {"edge_key": "e\x1f1", "edge_type": "T", "edge_id": "e", "revision": 1, "is_current": True},
        }
        edge = _decode_tg_edge(raw)
        self.assertEqual(edge["properties"], {})


class StoreGetNodeDirectTests(unittest.TestCase):
    def test_get_node_uses_get_vertex_and_decodes(self) -> None:
        stub = _StubHTTP()
        stub.vertex_result = {
            "v_id": "ns1\x1fEntity\x1fperson:ada",
            "attributes": {
                "ns": "ns1",
                "label": "Entity",
                "extra_label": "",
                "node_id": "person:ada",
                "doc": '{"name":"Ada","age":37}',
            },
        }
        store = _make_store(stub)

        node = asyncio.run(store.get_node("ns1", "Entity", "person:ada"))

        self.assertIsNotNone(node)
        assert node is not None
        self.assertEqual(node["ns"], "ns1")
        self.assertEqual(node["label"], "Entity")
        self.assertEqual(node["id"], "person:ada")
        self.assertEqual(node["properties"], {"name": "Ada", "age": 37})
        self.assertEqual(node["pk"], "ns1\x1fEntity\x1fperson:ada")
        # Verify it called get_vertex, not run_query
        self.assertEqual(len(stub.calls), 1)
        name, args, _ = stub.calls[0]
        self.assertEqual(name, "get_vertex")
        self.assertEqual(args[0], "TMNode")
        self.assertEqual(args[1], "ns1\x1fEntity\x1fperson:ada")

    def test_get_node_returns_none_when_missing(self) -> None:
        stub = _StubHTTP()
        stub.vertex_result = None
        store = _make_store(stub)

        node = asyncio.run(store.get_node("ns1", "Entity", "missing"))

        self.assertIsNone(node)
        self.assertEqual(stub.calls[0][0], "get_vertex")

    def test_get_node_propagates_store_error(self) -> None:
        stub = _StubHTTP()
        stub.raise_on["get_vertex"] = StoreError("boom", code="store_auth_failed")
        store = _make_store(stub)
        with self.assertRaises(StoreError) as ctx:
            asyncio.run(store.get_node("ns1", "Entity", "x"))
        self.assertEqual(ctx.exception.code, "store_auth_failed")

    def test_get_node_reads_from_tx_buffer(self) -> None:
        # When in a transaction and vertex was buffered, get_node should return buffered value
        # without calling get_vertex.
        stub = _StubHTTP()
        store = _make_store(stub)
        store._tx_active = True
        pk = "ns1\x1fEntity\x1fperson:ada"
        store._tx_vertices[pk] = {
            "ns": {"value": "ns1"},
            "label": {"value": "Entity"},
            "extra_label": {"value": ""},
            "node_id": {"value": "person:ada"},
            "doc": {"value": '{"name":"Buffered"}'},
        }
        node = asyncio.run(store.get_node("ns1", "Entity", "person:ada"))
        self.assertIsNotNone(node)
        assert node is not None
        self.assertEqual(node["properties"]["name"], "Buffered")
        # No HTTP call made
        self.assertEqual(stub.calls, [])


class StoreMatchEdgesDirectTests(unittest.TestCase):
    def _edge_raw(
        self,
        *,
        from_id="person:ada",
        to_id="org:tg",
        edge_type="WORKS_AT",
        edge_id="rel:1",
        revision=1,
        is_current=True,
        ns="ns1",
        from_label="Entity",
        to_label="Entity",
        doc='{"role":"eng"}',
        use_restpp=False,
    ) -> dict[str, Any]:
        from_pk = f"{ns}\x1f{from_label}\x1f{from_id}"
        to_pk = f"{ns}\x1f{to_label}\x1f{to_id}"
        raw: dict[str, Any] = {
            "attributes": {
                "edge_key": f"{edge_id}\x1f{revision}",
                "ns": ns,
                "edge_type": edge_type,
                "edge_id": edge_id,
                "revision": revision,
                "is_current": is_current,
                "from_label": from_label,
                "to_label": to_label,
                "doc": doc,
            }
        }
        if use_restpp:
            raw["v_id1"] = from_pk
            raw["v_id2"] = to_pk
        else:
            raw["from_id"] = from_pk
            raw["to_id"] = to_pk
        return raw

    def test_match_edges_uses_direct_endpoint_when_from_id_and_label(self) -> None:
        stub = _StubHTTP()
        stub.edges_result = [
            self._edge_raw(use_restpp=True),
            self._edge_raw(edge_id="rel:2", to_id="org:other", doc='{"role":"advisor"}', use_restpp=True),
        ]
        store = _make_store(stub)

        edges = asyncio.run(store.match_edges("ns1", from_label="Entity", from_id="person:ada"))

        self.assertEqual(len(edges), 2)
        self.assertEqual(edges[0]["id"], "rel:1")
        self.assertEqual(edges[1]["to_id"], "org:other")
        # Only get_edges_from called, no run_query
        self.assertEqual([c[0] for c in stub.calls], ["get_edges_from"])
        _, args, _ = stub.calls[0]
        self.assertEqual(args, ("TMNode", "ns1\x1fEntity\x1fperson:ada", "TMEdge"))

    def test_match_edges_applies_filters_on_direct_path(self) -> None:
        stub = _StubHTTP()
        stub.edges_result = [
            self._edge_raw(
                edge_id="r1",
                to_id="org:a",
                to_label="Entity",
                edge_type="WORKS_AT",
                is_current=True,
                doc='{"role":"eng","k":"v"}',
                use_restpp=True,
            ),
            self._edge_raw(
                edge_id="r2",
                to_id="org:b",
                to_label="Org",
                edge_type="WORKS_AT",
                is_current=True,
                doc='{"role":"eng"}',
                use_restpp=True,
            ),  # wrong to_label
            self._edge_raw(
                edge_id="r3",
                to_id="org:c",
                to_label="Entity",
                edge_type="KNOWS",
                is_current=True,
                doc='{"role":"eng"}',
                use_restpp=True,
            ),  # wrong type
            self._edge_raw(
                edge_id="r4",
                to_id="org:d",
                to_label="Entity",
                edge_type="WORKS_AT",
                is_current=False,
                doc='{"role":"eng"}',
                use_restpp=True,
            ),  # not current
            self._edge_raw(
                edge_id="r5",
                to_id="org:e",
                to_label="Entity",
                edge_type="WORKS_AT",
                is_current=True,
                doc='{"role":"ceo"}',
                use_restpp=True,
            ),  # where mismatch
            self._edge_raw(
                edge_id="r0",
                to_id="org:z",
                to_label="Entity",
                edge_type="WORKS_AT",
                is_current=True,
                doc='{"role":"eng"}',
                use_restpp=True,
            ),  # id_gt filters out (r0 <= r0 not true but test below)
        ]
        store = _make_store(stub)

        edges = asyncio.run(
            store.match_edges(
                "ns1",
                from_label="Entity",
                from_id="person:ada",
                to_label="Entity",
                edge_type="WORKS_AT",
                current_only=True,
                where={"role": "eng"},
            )
        )

        self.assertEqual(
            [e["id"] for e in edges], ["r1", "r0"]
        )  # r0 passes filters (id 'r0' not filtered by id_gt absent)

    def test_match_edges_id_gt_skip_limit_on_direct_path(self) -> None:
        stub = _StubHTTP()
        stub.edges_result = [
            self._edge_raw(edge_id="a", to_id="o1", use_restpp=True),
            self._edge_raw(edge_id="b", to_id="o2", use_restpp=True),
            self._edge_raw(edge_id="c", to_id="o3", use_restpp=True),
            self._edge_raw(edge_id="d", to_id="o4", use_restpp=True),
        ]
        store = _make_store(stub)

        edges = asyncio.run(
            store.match_edges(
                "ns1",
                from_label="Entity",
                from_id="person:ada",
                id_gt="a",
                skip=1,
                limit=1,
            )
        )
        # after id_gt > 'a': b,c,d; skip 1 => c,d; limit 1 => c
        self.assertEqual([e["id"] for e in edges], ["c"])

    def test_match_edges_ns_filter_on_direct_path(self) -> None:
        stub = _StubHTTP()
        stub.edges_result = [
            self._edge_raw(ns="other", edge_id="x1", use_restpp=True),
            self._edge_raw(ns="ns1", edge_id="x2", use_restpp=True),
        ]
        store = _make_store(stub)
        edges = asyncio.run(store.match_edges("ns1", from_label="Entity", from_id="person:ada"))
        self.assertEqual([e["id"] for e in edges], ["x2"])

    def test_match_edges_falls_back_to_query_when_no_from_id(self) -> None:
        stub = _StubHTTP()
        stub.query_results["tm_match_edges"] = {
            "error": False,
            "results": [
                {
                    "edges": [
                        {
                            "from_id": "ns1\x1fEntity\x1fperson:ada",
                            "to_id": "ns1\x1fEntity\x1forg:tg",
                            "attributes": {
                                "edge_key": "rel:1\x1f1",
                                "ns": "ns1",
                                "edge_type": "WORKS_AT",
                                "edge_id": "rel:1",
                                "revision": 1,
                                "is_current": True,
                                "from_label": "Entity",
                                "to_label": "Entity",
                                "doc": '{"role":"eng"}',
                            },
                        }
                    ]
                }
            ],
        }
        store = _make_store(stub)

        # No from_id -> must use run_query fallback
        edges = asyncio.run(store.match_edges("ns1", edge_type="WORKS_AT"))

        self.assertEqual(len(edges), 1)
        self.assertEqual(edges[0]["id"], "rel:1")
        self.assertEqual([c[0] for c in stub.calls], ["run_query"])
        _, args, _ = stub.calls[0]
        self.assertEqual(args[0], "tm_match_edges")
        self.assertEqual(args[1]["ns_filter"], "ns1")
        self.assertEqual(args[1]["edge_type"], "WORKS_AT")
        self.assertEqual(args[1]["from_id"], "")

    def test_match_edges_falls_back_when_from_id_without_from_label(self) -> None:
        # from_id alone is not enough for direct PK lookup (label needed) -> fallback
        stub = _StubHTTP()
        stub.query_results["tm_match_edges"] = {"error": False, "results": [{"edges": []}]}
        store = _make_store(stub)
        edges = asyncio.run(store.match_edges("ns1", from_id="person:ada"))
        self.assertEqual(edges, [])
        self.assertEqual([c[0] for c in stub.calls], ["run_query"])

    def test_match_edges_direct_path_propagates_error(self) -> None:
        stub = _StubHTTP()
        stub.raise_on["get_edges_from"] = TransientError("timeout", code="query_failed")
        store = _make_store(stub)
        with self.assertRaises(TransientError):
            asyncio.run(store.match_edges("ns1", from_label="Entity", from_id="person:ada"))


if __name__ == "__main__":
    unittest.main()
