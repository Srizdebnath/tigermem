"""Tests for TigerVector seeding, export-typed-schema CLI, client wiring, and ops SQLiteStore fixes."""

from __future__ import annotations

import asyncio
import json
import threading
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path
from typing import Any

import pytest

from tigermem import cli
from tigermem.client import SyncTigerMem, TigerMem
from tigermem.errors import ValidationError
from tigermem.ids import content_hash as ids_content_hash
from tigermem.retrieval import retrieve, retrieve_from_data
from tigermem.stores._docrows import StoreError
from tigermem.stores.sqlite import SQLiteStore
from tigermem.stores.tigergraph import TigerGraphStore
from tigermem.sync import content_hash as sync_content_hash, normalize_text
from tigermem.tiers import CEILINGS, LADDERS, PRESETS, clamp, require_tier


class _MockEmbedder:
    def embed(self, texts: list[str]) -> list[list[float]]:
        return [[1.0, 0.0, 0.0] for _ in texts]


def _start_ephemeral_tg_server(handler_fn: Any) -> tuple[HTTPServer, str, list[dict[str, Any]]]:
    recorded: list[dict[str, Any]] = []

    class Handler(BaseHTTPRequestHandler):
        def do_POST(self) -> None:  # noqa: N802
            length = int(self.headers.get("Content-Length", "0"))
            raw = self.rfile.read(length).decode("utf-8") if length > 0 else "{}"
            body = json.loads(raw) if raw.strip() else {}
            recorded.append({"method": "POST", "path": self.path, "body": body})
            status, payload = handler_fn("POST", self.path, body)
            out = json.dumps(payload).encode("utf-8")
            self.send_response(status)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(out)))
            self.end_headers()
            self.wfile.write(out)

        def do_GET(self) -> None:  # noqa: N802
            recorded.append({"method": "GET", "path": self.path, "body": None})
            status, payload = handler_fn("GET", self.path, None)
            out = json.dumps(payload).encode("utf-8")
            self.send_response(status)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(out)))
            self.end_headers()
            self.wfile.write(out)

        def log_message(self, format: str, *args: Any) -> None:
            return

    server = HTTPServer(("127.0.0.1", 0), Handler)
    port = server.server_address[1]
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    return server, f"http://127.0.0.1:{port}", recorded


def test_tiers_support_tigervector_opt_in() -> None:
    assert "tigervector" in LADDERS["seeds"]
    assert PRESETS["max"]["seeds"] == "embeddings"
    assert CEILINGS["balanced"]["seeds"] == "synonyms"
    assert CEILINGS["max"]["seeds"] == "tigervector"
    require_tier("seeds", "tigervector")
    assert clamp("seeds", "tigervector", "light") == "bm25"
    assert clamp("seeds", "tigervector", "balanced") == "synonyms"
    assert clamp("seeds", "tigervector", "max") == "tigervector"


def test_sync_content_hash_reuses_ids_blake2b() -> None:
    raw = "\ufeffHello\r\nTigerMem\r\n"
    assert sync_content_hash(raw) == ids_content_hash(normalize_text(raw).encode("utf-8"))
    assert len(sync_content_hash(raw)) == 24


def test_tigergraph_upsert_embeddings_and_vector_search_wire() -> None:
    async def run() -> None:
        def handler(method: str, path: str, body: Any) -> tuple[int, dict[str, Any]]:
            if path.startswith("/restpp/graph/"):
                return 200, {"error": False, "results": [{"accepted_vertices": 2}]}
            if path.endswith("/tm_vector_search"):
                return 200, {
                    "error": False,
                    "results": [
                        {
                            "seeds": [
                                {
                                    "node_id": "person:alice",
                                    "label": "Entity",
                                    "score": 0.91,
                                    "hop": 0,
                                    "doc": json.dumps({"name": "Alice"}),
                                }
                            ],
                            "seed_count": 1,
                            "expanded_count": 0,
                        }
                    ],
                }
            return 404, {"error": True, "message": "not found"}

        server, url, recorded = _start_ephemeral_tg_server(handler)
        store = TigerGraphStore(url, graph="tigermem", allow_http=True, max_retries=0)
        try:
            count = await store.upsert_embeddings(
                "ns1",
                {
                    "person:alice": [0.1, 0.2, 0.3],
                    "org:acme": [0.4, 0.5, 0.6],
                },
                label="Entity",
            )
            assert count == 2
            assert recorded[0]["path"].startswith("/restpp/graph/tigermem")
            verts = recorded[0]["body"]["vertices"]["TMNode"]
            assert "ns1\x1fEntity\x1fperson:alice" in verts
            assert verts["ns1\x1fEntity\x1fperson:alice"]["embedding"]["value"] == [0.1, 0.2, 0.3]

            hits = await store.vector_search(
                "ns1",
                [0.1, 0.2, 0.3],
                top_k=5,
                expand_depth=1,
                edge_types=["WORKS_AT"],
            )
            assert len(hits) == 1
            assert hits[0]["node_id"] == "person:alice"
            assert hits[0]["score"] == pytest.approx(0.91)
            assert hits[0]["properties"] == {"name": "Alice"}

            q_body = recorded[1]["body"]
            assert q_body["ns_val"] == "ns1"
            assert q_body["top_k"] == 5
            assert q_body["edge_types"] == ["WORKS_AT"]

            with pytest.raises(StoreError) as dim_exc:
                await store.upsert_embeddings("ns1", {"a": [1.0, 2.0], "b": [1.0]})
            assert dim_exc.value.code == "invalid_input"
        finally:
            await store.close()
            server.shutdown()
            server.server_close()

    asyncio.run(run())


def test_tigergraph_tigervector_not_configured_error() -> None:
    async def run() -> None:
        def handler(method: str, path: str, body: Any) -> tuple[int, dict[str, Any]]:
            if path.startswith("/restpp/graph/"):
                return 400, {"error": True, "message": "Unknown attribute 'embedding' on vertex TMNode"}
            if path.endswith("/tm_vector_search"):
                return 404, {"error": True, "message": "Query tm_vector_search is not installed"}
            return 404, {"error": True, "message": "not found"}

        server, url, _ = _start_ephemeral_tg_server(handler)
        store = TigerGraphStore(url, graph="tigermem", allow_http=True, max_retries=0)
        try:
            with pytest.raises(StoreError) as exc1:
                await store.upsert_embeddings("ns1", {"person:alice": [0.1, 0.2]})
            assert exc1.value.code == "tigervector_not_configured"

            with pytest.raises(StoreError) as exc2:
                await store.vector_search("ns1", [0.1, 0.2])
            assert exc2.value.code == "tigervector_not_configured"
        finally:
            await store.close()
            server.shutdown()
            server.server_close()

    asyncio.run(run())


def test_retrieval_tigervector_wiring_and_errors() -> None:
    async def run() -> None:
        # 1. retrieve_from_data rejects tigervector
        with pytest.raises(ValidationError) as exc_sync:
            retrieve_from_data("alice", [], [], seeds="tigervector", embedder=_MockEmbedder())
        assert exc_sync.value.field == "seeds"

        # 2. SQLiteStore without vector_search raises ValidationError
        sqlite = SQLiteStore(":memory:")
        await sqlite.initialize()
        try:
            with pytest.raises(ValidationError) as exc_store:
                await retrieve(sqlite, "ns1", "alice", seeds="tigervector", embedder=_MockEmbedder())
            assert exc_store.value.field == "seeds"
        finally:
            await sqlite.close()

        # 3. TigerGraphStore wired to ephemeral HTTP server uses vector_search scores
        def handler(method: str, path: str, body: Any) -> tuple[int, dict[str, Any]]:
            if path.endswith("/tm_match_nodes"):
                return 200, {
                    "error": False,
                    "results": [
                        {
                            "nodes": [
                                {
                                    "v_id": "ns1\x1fEntity\x1fperson:alice",
                                    "attributes": {
                                        "ns": "ns1",
                                        "label": "Entity",
                                        "node_id": "person:alice",
                                        "doc": json.dumps({"name": "Alice", "type": "person"}),
                                    },
                                }
                            ]
                        }
                    ],
                }
            if path.endswith("/tm_match_edges"):
                return 200, {"error": False, "results": [{"edges": []}]}
            if path.endswith("/tm_vector_search"):
                return 200, {
                    "error": False,
                    "results": [
                        {
                            "seeds": [
                                {
                                    "node_id": "person:alice",
                                    "label": "Entity",
                                    "score": 0.88,
                                    "hop": 0,
                                    "doc": json.dumps({"name": "Alice"}),
                                }
                            ]
                        }
                    ],
                }
            return 404, {"error": True, "message": "not found"}

        server, url, _ = _start_ephemeral_tg_server(handler)
        tg = TigerGraphStore(url, graph="tigermem", allow_http=True, max_retries=0)
        try:
            with pytest.raises(ValidationError) as exc_emb:
                await retrieve(tg, "ns1", "alice", seeds="tigervector")
            assert exc_emb.value.field == "embedder"

            res = await retrieve(tg, "ns1", "alice", seeds="tigervector", embedder=_MockEmbedder(), explain=True)
            assert res.tiers["seeds"] == "tigervector"
        finally:
            await tg.close()
            server.shutdown()
            server.server_close()

    asyncio.run(run())


def test_cli_export_typed_schema(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    tbox = {
        "entity_types": {
            "person": {"properties": {"name": "string", "age": "int"}},
            "organization": {"properties": {"name": "string"}},
        },
        "relation_types": {
            "WORKS_AT": {"from_types": ["person"], "to_types": ["organization"]},
        },
    }
    schema_json = json.dumps(tbox)

    rc = cli.main(["export-typed-schema", "--schema-json", schema_json, "--graph-name", "DemoTyped"])
    assert rc == 0
    out = capsys.readouterr().out
    assert "CREATE VERTEX Person" in out
    assert "WORKS_AT" in out
    assert "DISCRIMINATOR" in out

    out_dir = tmp_path / "gsql_out"
    rc2 = cli.main(
        [
            "export-typed-schema",
            "--schema-json",
            schema_json,
            "--graph-name",
            "DemoTyped",
            "--vector-dim",
            "384",
            "--output-dir",
            str(out_dir),
        ]
    )
    assert rc2 == 0
    written = json.loads(capsys.readouterr().out)
    assert Path(written["schema"]).exists()
    assert Path(written["loading_job"]).exists()
    assert Path(written["vectors"]).exists()


def test_client_e2e_insert_retrieve_diff_citations_on_sqlite() -> None:
    async def run() -> None:
        store = SQLiteStore(":memory:")
        async with TigerMem(store, ns="demo") as mem:
            ins = await mem.insert.facts(
                entities=[
                    {"type": "person", "name": "Alice"},
                    {"type": "organization", "name": "Acme"},
                ],
                relations=[
                    {
                        "from_id": "person:alice",
                        "type": "WORKS_AT",
                        "to_id": "organization:acme",
                        "event_time": "2026-06-01T00:00:00Z",
                    }
                ],
                source_id="src-1",
            )
            assert ins.entities_upserted == 2
            assert ins.relations_upserted == 1

            t_ins = await mem.insert.text("Alice works at Acme Corporation.", source_id="src-text-1")
            assert t_ins.chunks_created == 1

            res = await mem.retrieve("Alice Acme", numbered=True)
            assert len(res.items) >= 1

            hits = await mem.search("Alice")
            assert len(hits) >= 1

            nbrs = await mem.neighbors("person:alice")
            assert any(n.entity_id == "organization:acme" for n in nbrs)

            path = await mem.shortest_path("person:alice", "organization:acme")
            assert path is not None
            assert path.hops == 1

            diff_res = await mem.diff("2020-01-01T00:00:00Z", timeline=True)
            assert len(diff_res.added_nodes) >= 2

            ans = await mem.check_answerable("Where does Alice work?")
            assert ans.answerable is True

            cit = mem.check_citations("Alice works at Acme [1].", res)
            assert len(cit.cited_indices) >= 1

    asyncio.run(run())


def test_sync_client_and_ops_sqlite_regression() -> None:
    store = SQLiteStore(":memory:")
    with SyncTigerMem(store, ns="reg") as mem:
        alice = mem.entities.create("person", "Alice")
        acme = mem.entities.create("organization", "Acme")
        alice_id = alice["entity"]["id"] if "entity" in alice else alice["id"]
        acme_id = acme["entity"]["id"] if "entity" in acme else acme["id"]
        rel = mem.relations.create(alice_id, "WORKS_AT", acme_id)
        assert rel["relation"]["id"].startswith("relation:")

        found = mem.entities.find("Alice")
        assert len(found) >= 1
