"""Wire-level HTTP transport and TigerGraphStore tests using an ephemeral local HTTP server."""

from __future__ import annotations

import asyncio
import json
import threading
import time
import unittest
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from typing import Any

from tigermem.stores._docrows import StoreError, TransientError, ValidationError
from tigermem.stores._tg_http import (
    TigerGraphHTTPClient,
    TigerGraphHTTPConfig,
    normalize_base_url,
    redact_secrets,
)
from tigermem.stores.tigergraph import TigerGraphStore


class _MockSavannaServer:
    """In-process HTTP server implementing real TigerGraph 4.x RESTPP wire protocol."""

    def __init__(self) -> None:
        self.requests: list[tuple[str, str, dict[str, str], Any]] = []
        self.attempts_503: int = 0
        self.delay_seconds: float = 0.0
        self.mode: str = "ok"
        self.issued_token: str = "tok-ephemeral-super-secret-value"
        self.expected_secret: str = "sec-ephemeral-super-secret-value"
        self.upserts: list[dict[str, Any]] = []

        parent = self

        class _Handler(BaseHTTPRequestHandler):
            def log_message(self, format: str, *args: Any) -> None:
                return

            def _send_json(self, code: int, payload: dict[str, Any]) -> None:
                data = json.dumps(payload).encode("utf-8")
                self.send_response(code)
                self.send_header("Content-Type", "application/json")
                self.send_header("Content-Length", str(len(data)))
                self.end_headers()
                self.wfile.write(data)

            def do_GET(self) -> None:
                parent.requests.append(("GET", self.path, dict(self.headers), None))
                if parent.delay_seconds:
                    time.sleep(parent.delay_seconds)
                if parent.mode == "paused":
                    self._send_json(503, {"error": True, "message": "Savanna workgroup is paused; please resume."})
                    return
                if parent.mode == "auth":
                    self._send_json(
                        401,
                        {"error": True, "message": f"Invalid bearer token {parent.issued_token}"},
                    )
                    return
                if parent.mode == "not_found":
                    self._send_json(404, {"error": True, "message": "Graph not found"})
                    return
                if parent.mode == "flaky503":
                    parent.attempts_503 += 1
                    if parent.attempts_503 < 3:
                        self._send_json(503, {"error": True, "message": "Temporary gateway error"})
                        return

                # Direct vertex/edge RESTPP reads used by optimized store paths.
                if "/vertices/" in self.path:
                    status = getattr(parent, "vertex_status", 200)
                    payload = getattr(parent, "vertex_response", None)
                    if payload is None:
                        payload = {"error": False, "results": []}
                    self._send_json(status, payload)
                    return
                if "/edges/" in self.path:
                    status = getattr(parent, "edges_status", 200)
                    payload = getattr(parent, "edges_response", None)
                    if payload is None:
                        payload = {"error": False, "results": []}
                    self._send_json(status, payload)
                    return

                self._send_json(200, {"error": False, "message": "Hello GSQL"})

            def do_POST(self) -> None:
                length = int(self.headers.get("Content-Length", "0"))
                raw = self.rfile.read(length).decode("utf-8") if length else "{}"
                body = json.loads(raw) if raw else {}
                parent.requests.append(("POST", self.path, dict(self.headers), body))

                if self.path == "/gsql/v1/tokens":
                    if parent.mode == "legacy_token":
                        self._send_json(404, {"error": True, "message": "Not found"})
                        return
                    if body.get("secret") != parent.expected_secret:
                        self._send_json(401, {"error": True, "message": f"Bad secret {body.get('secret')}"})
                        return
                    self._send_json(200, {"error": False, "token": parent.issued_token})
                    return

                if self.path == "/restpp/requesttoken":
                    self._send_json(200, {"error": False, "results": {"token": parent.issued_token}})
                    return

                if self.path.startswith("/restpp/graph/"):
                    parent.upserts.append(body)
                    self._send_json(200, {"error": False, "results": [{"accepted_vertices": 1}]})
                    return

                if self.path.endswith("/tm_schema_version"):
                    self._send_json(
                        200, {"error": False, "results": [{"schema_version": 1, "schema_name": "TMNode+TMEdge"}]}
                    )
                    return

                if self.path.endswith("/tm_match_nodes"):
                    self._send_json(
                        200,
                        {
                            "error": False,
                            "results": [
                                {
                                    "nodes": [
                                        {
                                            "v_id": "ns1\x1fEntity\x1fperson:ada",
                                            "attributes": {
                                                "pk": "ns1\x1fEntity\x1fperson:ada",
                                                "ns": "ns1",
                                                "label": "Entity",
                                                "extra_label": "",
                                                "node_id": "person:ada",
                                                "doc": '{"name":"Ada"}',
                                            },
                                        }
                                    ]
                                }
                            ],
                        },
                    )
                    return

                if self.path.startswith("/restpp/cypher/"):
                    self._send_json(200, {"error": False, "results": [{"n": "person:ada"}, {"n": "person:grace"}]})
                    return

                self._send_json(200, {"error": False, "results": []})

        self._server = ThreadingHTTPServer(("127.0.0.1", 0), _Handler)
        self.port = self._server.server_address[1]
        self._thread = threading.Thread(target=self._server.serve_forever, daemon=True)
        self._thread.start()

    def close(self) -> None:
        self._server.shutdown()
        self._server.server_close()


class TigerGraphHTTPTests(unittest.TestCase):
    def setUp(self) -> None:
        self.srv = _MockSavannaServer()

    def tearDown(self) -> None:
        self.srv.close()

    def _client(self, **kwargs: Any) -> TigerGraphHTTPClient:
        cfg = TigerGraphHTTPConfig(
            host=f"http://127.0.0.1:{self.srv.port}",
            graph="tigermem",
            allow_http=True,
            retry_backoff_base=0.01,
            retry_backoff_cap=0.02,
            **kwargs,
        )
        return TigerGraphHTTPClient(cfg)

    def test_normalize_base_url_rejects_plain_http_and_creds(self) -> None:
        self.assertEqual(normalize_base_url("demo.tgcloud.io"), "https://demo.tgcloud.io")
        with self.assertRaises(ValidationError):
            normalize_base_url("http://demo.tgcloud.io")
        with self.assertRaises(ValidationError):
            normalize_base_url("https://user:pass@demo.tgcloud.io")

    def test_redact_secrets(self) -> None:
        raw = "Authorization: Bearer abc123SECRET token=xyz999 my_super_secret"
        clean = redact_secrets(raw, ("my_super_secret",))
        self.assertNotIn("abc123SECRET", clean)
        self.assertNotIn("xyz999", clean)
        self.assertNotIn("my_super_secret", clean)
        self.assertIn("[REDACTED]", clean)

    def test_secret_to_token_exchange_and_legacy_fallback(self) -> None:
        client = self._client(secret=self.srv.expected_secret)
        self.assertEqual(client.restpp_echo()["error"], False)
        auth_hdr = self.srv.requests[-1][2].get("Authorization")
        self.assertEqual(auth_hdr, f"Bearer {self.srv.issued_token}")

        # Legacy /restpp/requesttoken fallback when /gsql/v1/tokens returns 404
        self.srv.mode = "legacy_token"
        client2 = self._client(secret=self.srv.expected_secret)
        self.assertEqual(client2.ensure_token(), self.srv.issued_token)

    def test_error_mapping_and_secret_redaction(self) -> None:
        self.srv.mode = "paused"
        client = self._client(token=self.srv.issued_token, max_retries=0)
        with self.assertRaises(StoreError) as ctx:
            client.restpp_echo()
        self.assertEqual(ctx.exception.code, "store_not_started")
        self.assertTrue(ctx.exception.retryable)

        self.srv.mode = "auth"
        with self.assertRaises(StoreError) as ctx2:
            client.restpp_echo()
        self.assertEqual(ctx2.exception.code, "store_auth_failed")
        self.assertNotIn(self.srv.issued_token, str(ctx2.exception))
        self.assertIn("[REDACTED]", str(ctx2.exception))

        self.srv.mode = "not_found"
        with self.assertRaises(StoreError) as ctx3:
            client.restpp_echo()
        self.assertEqual(ctx3.exception.code, "database_not_found")

    def test_retry_on_503_and_timeout(self) -> None:
        self.srv.mode = "flaky503"
        client = self._client(token=self.srv.issued_token, max_retries=3)
        resp = client.restpp_echo()
        self.assertEqual(resp["message"], "Hello GSQL")
        self.assertEqual(self.srv.attempts_503, 3)

        self.srv.mode = "ok"
        self.srv.delay_seconds = 0.2
        fast = self._client(token=self.srv.issued_token, timeout=0.05, max_retries=0)
        with self.assertRaises(TransientError) as ctx:
            fast.restpp_echo()
        self.assertEqual(ctx.exception.code, "query_failed")
        self.assertTrue(ctx.exception.retryable)

    def test_tigergraph_store_tx_flush_and_cypher_guard(self) -> None:
        async def _run() -> None:
            store = TigerGraphStore(
                host=f"http://127.0.0.1:{self.srv.port}",
                graph="tigermem",
                token=self.srv.issued_token,
                allow_http=True,
            )
            self.assertTrue(store.AUTO_COMMIT)
            await store.initialize()

            # Transaction buffers and flushes once atomically
            async with store.transaction():
                await store.upsert_node("ns1", "Entity", "person:ada", {"name": "Ada"})
                await store.upsert_node("ns1", "Entity", "org:tg", {"name": "TigerGraph"})
                await store.create_edge(
                    "ns1", "WORKS_AT", "rel:1", "Entity", "person:ada", "Entity", "org:tg", {"role": "eng"}
                )
            self.assertEqual(len(self.srv.upserts), 1)
            self.assertIn("vertices", self.srv.upserts[0])
            self.assertIn("edges", self.srv.upserts[0])

            # Exception inside transaction discards buffer
            try:
                async with store.transaction():
                    await store.upsert_node("ns1", "Entity", "person:discard", {"name": "No"})
                    raise RuntimeError("abort")
            except RuntimeError:
                pass
            self.assertEqual(len(self.srv.upserts), 1)

            # Query decoding
            nodes = await store.match_nodes("ns1", label="Entity")
            self.assertEqual(len(nodes), 1)
            self.assertEqual(nodes[0]["properties"]["name"], "Ada")

            # openCypher read-only guard + row cap
            with self.assertRaises(ValidationError) as ctx:
                await store.run_cypher("MATCH (n) SET n.x = 1 RETURN n")
            self.assertEqual(ctx.exception.code, "read_only_query")

            rows = await store.run_cypher("MATCH (n) RETURN n", max_rows=1)
            self.assertEqual(len(rows), 1)

            await store.close()
            await store.close()
            with self.assertRaises(StoreError) as ctx2:
                await store.get_node("ns1", "Entity", "person:ada")
            self.assertEqual(ctx2.exception.code, "store_closed")

        asyncio.run(_run())


if __name__ == "__main__":
    unittest.main()


class TigerGraphDirectReadHTTPTests(unittest.TestCase):
    def setUp(self) -> None:
        self.srv = _MockSavannaServer()

    def tearDown(self) -> None:
        self.srv.close()

    def _client(self, **kwargs: Any) -> TigerGraphHTTPClient:
        cfg = TigerGraphHTTPConfig(
            host=f"http://127.0.0.1:{self.srv.port}",
            graph="tigermem",
            allow_http=True,
            retry_backoff_base=0.01,
            retry_backoff_cap=0.02,
            **kwargs,
        )
        return TigerGraphHTTPClient(cfg)

    def test_get_vertex_happy_path_and_missing(self) -> None:
        client = self._client(token=self.srv.issued_token, max_retries=0)
        self.srv.vertex_response = {
            "error": False,
            "results": [
                {
                    "v_id": "ns1\x1fEntity\x1fperson:ada",
                    "attributes": {
                        "ns": "ns1",
                        "label": "Entity",
                        "node_id": "person:ada",
                        "doc": '{"name":"Ada"}',
                    },
                }
            ],
        }
        got = client.get_vertex("TMNode", "ns1\x1fEntity\x1fperson:ada")
        self.assertIsInstance(got, dict)
        self.assertEqual(got["v_id"], "ns1\x1fEntity\x1fperson:ada")
        req = self.srv.requests[-1]
        self.assertEqual(req[0], "GET")
        self.assertIn("/restpp/graph/tigermem/vertices/TMNode/", req[1])
        self.assertIn("person%3Aada", req[1])  # encoded PK segment

        self.srv.vertex_response = {"error": False, "results": []}
        self.assertIsNone(client.get_vertex("TMNode", "missing"))

        # RESTPP-3002 / missing vertex mapped to None
        self.srv.vertex_status = 404
        self.srv.vertex_response = {"error": True, "message": "REST-3002 vertex does not exist"}
        self.assertIsNone(client.get_vertex("TMNode", "missing"))

    def test_get_vertex_propagates_other_errors(self) -> None:
        client = self._client(token=self.srv.issued_token, max_retries=0)
        self.srv.vertex_status = 401
        self.srv.vertex_response = {"error": True, "message": "bad token"}
        with self.assertRaises(StoreError) as ctx:
            client.get_vertex("TMNode", "pk")
        self.assertEqual(ctx.exception.code, "store_auth_failed")

        client2 = self._client(token=self.srv.issued_token, max_retries=0)
        self.srv.vertex_status = 503
        self.srv.vertex_response = {"error": True, "message": "Temporary gateway error"}
        with self.assertRaises(TransientError) as ctx2:
            client2.get_vertex("TMNode", "pk")
        self.assertEqual(ctx2.exception.code, "transient_error")

    def test_get_edges_from_happy_path_missing_and_errors(self) -> None:
        client = self._client(token=self.srv.issued_token, max_retries=0)
        self.srv.edges_response = {
            "error": False,
            "results": [
                {
                    "from_id": "ns1\x1fEntity\x1fperson:ada",
                    "to_id": "ns1\x1fEntity\x1forg:tg",
                    "attributes": {"edge_key": "rel:1\x1f1", "edge_type": "WORKS_AT"},
                }
            ],
        }
        edges = client.get_edges_from("TMNode", "ns1\x1fEntity\x1fperson:ada", "TMEdge")
        self.assertEqual(len(edges), 1)
        self.assertEqual(edges[0]["attributes"]["edge_type"], "WORKS_AT")
        req = self.srv.requests[-1]
        self.assertEqual(req[0], "GET")
        self.assertIn("/restpp/graph/tigermem/edges/TMNode/", req[1])
        self.assertTrue(req[1].endswith("/TMEdge"))

        self.srv.edges_response = {"error": False, "results": []}
        self.assertEqual(client.get_edges_from("TMNode", "missing"), [])

        self.srv.edges_status = 404
        self.srv.edges_response = {"error": True, "message": "REST-3002 vertex does not exist"}
        self.assertEqual(client.get_edges_from("TMNode", "missing"), [])

        self.srv.edges_status = 401
        self.srv.edges_response = {"error": True, "message": "bad token"}
        with self.assertRaises(StoreError) as ctx:
            client.get_edges_from("TMNode", "pk")
        self.assertEqual(ctx.exception.code, "store_auth_failed")
