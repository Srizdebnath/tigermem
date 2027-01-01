"""Unit and real stdio JSON-RPC tests for tigermem.mcp."""

from __future__ import annotations

import asyncio
import json
import os
import subprocess
import sys
import unittest
from pathlib import Path
from types import SimpleNamespace

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from tigermem.mcp.server import (
    MCP_PROTOCOL_VERSION,
    MCPServer,
    assert_read_only_cypher,
)
from tigermem.mcp.spec import READ_TOOLS, WRITE_TOOLS
from tigermem.runtime import GraphSettings


class _TestError(Exception):
    def __init__(self, message: str, code: str, field: str | None = None) -> None:
        super().__init__(message)
        self.code = code
        self.field = field
        self.retryable = False


def _make_stub_client() -> SimpleNamespace:
    async def retrieve(query: str, **kwargs: object) -> dict[str, object]:
        return {"context": f"SOURCE | match for {query}", "passages": [], "facts": [], "tiers": {"seeds": "bm25"}}

    async def get_entity(id: str, **kwargs: object) -> dict[str, object]:
        if id == "missing":
            raise _TestError(f"Entity {id} not found", code="not_found", field="id")
        return {"record": {"id": id, "type": "Person", "name": "Ada"}}

    async def run_cypher(query: str, **kwargs: object) -> dict[str, object]:
        return {"rows": [{"query": query}], "count": 1, "truncated": False}

    async def create_entity(type: str, name: str, **kwargs: object) -> dict[str, object]:
        return {"record": {"id": f"{type.lower()}:{name.lower()}", "type": type, "name": name}}

    return SimpleNamespace(
        retrieve=retrieve,
        run_cypher=run_cypher,
        entities=SimpleNamespace(get=get_entity, create=create_entity),
    )


class TestCypherGuard(unittest.TestCase):
    def test_allows_read_only_and_ignores_string_literals(self) -> None:
        assert_read_only_cypher("MATCH (n:TMNode) RETURN n LIMIT 5")
        assert_read_only_cypher("MATCH (n) WHERE n.doc CONTAINS 'DELETE ME' // CREATE comment\nRETURN n")

    def test_rejects_mutating_clauses(self) -> None:
        for bad in (
            "CREATE (n:TMNode {id: '1'})",
            "MATCH (n) DETACH DELETE n",
            "MATCH (n) SET n.doc = '{}'",
            "MERGE (n:TMNode {id: '1'})",
            "DROP INDEX idx",
        ):
            with self.assertRaises(Exception) as ctx:
                assert_read_only_cypher(bad)
            self.assertIn(type(ctx.exception).__name__, ("ValueError", "ValidationError"))


class TestMCPServer(unittest.TestCase):
    def test_initialize_tools_list_and_write_gating(self) -> None:
        client = _make_stub_client()
        read_server = MCPServer(client=client, include_write=False)
        write_server = MCPServer(client=client, include_write=True)

        async def scenario() -> None:
            init = await read_server.handle_message({"jsonrpc": "2.0", "id": 1, "method": "initialize"})
            assert init is not None
            self.assertEqual(init["result"]["protocolVersion"], MCP_PROTOCOL_VERSION)

            notif = await read_server.handle_message({"jsonrpc": "2.0", "method": "notifications/initialized"})
            self.assertIsNone(notif)

            rlist = await read_server.handle_message({"jsonrpc": "2.0", "id": 2, "method": "tools/list"})
            assert rlist is not None
            rnames = [t["name"] for t in rlist["result"]["tools"]]
            self.assertEqual(len(rnames), len(READ_TOOLS))
            self.assertNotIn("create_entity", rnames)

            wlist = await write_server.handle_message({"jsonrpc": "2.0", "id": 3, "method": "tools/list"})
            assert wlist is not None
            wnames = [t["name"] for t in wlist["result"]["tools"]]
            self.assertEqual(len(wnames), len(READ_TOOLS) + len(WRITE_TOOLS))
            self.assertIn("create_entity", wnames)

            # Calling write tool on read-only server returns structured ToolError.
            denied = await read_server.handle_message(
                {
                    "jsonrpc": "2.0",
                    "id": 4,
                    "method": "tools/call",
                    "params": {"name": "create_entity", "arguments": {"type": "Person", "name": "Ada"}},
                }
            )
            assert denied is not None
            self.assertTrue(denied["result"]["isError"])
            self.assertEqual(denied["result"]["structuredContent"]["code"], "write_disabled")
            self.assertIsNotNone(denied["result"]["structuredContent"]["hint"])

            # Calling write tool on write server succeeds.
            ok = await write_server.handle_message(
                {
                    "jsonrpc": "2.0",
                    "id": 5,
                    "method": "tools/call",
                    "params": {"name": "create_entity", "arguments": {"type": "Person", "name": "Ada"}},
                }
            )
            assert ok is not None
            self.assertFalse(ok["result"]["isError"])
            self.assertEqual(ok["result"]["structuredContent"]["record"]["name"], "Ada")

        asyncio.run(scenario())

    def test_hint_deduplicated_once_per_session_and_cypher_guarded(self) -> None:
        settings = GraphSettings(tg_token="secret-tok-xyz")
        server = MCPServer(settings=settings, client=_make_stub_client(), include_write=False)

        async def scenario() -> None:
            first = await server.handle_message(
                {
                    "jsonrpc": "2.0",
                    "id": 1,
                    "method": "tools/call",
                    "params": {"name": "get_entity", "arguments": {"id": "missing"}},
                }
            )
            second = await server.handle_message(
                {
                    "jsonrpc": "2.0",
                    "id": 2,
                    "method": "tools/call",
                    "params": {"name": "get_entity", "arguments": {"id": "missing"}},
                }
            )
            assert first is not None and second is not None
            err1 = first["result"]["structuredContent"]
            err2 = second["result"]["structuredContent"]
            self.assertEqual(err1["code"], "not_found")
            self.assertIsNotNone(err1["hint"])
            self.assertIsNone(err2["hint"])

            # run_cypher guard blocks mutations and returns read_only_query error.
            blocked = await server.handle_message(
                {
                    "jsonrpc": "2.0",
                    "id": 3,
                    "method": "tools/call",
                    "params": {"name": "run_cypher", "arguments": {"query": "MATCH (n) DELETE n"}},
                }
            )
            assert blocked is not None
            self.assertTrue(blocked["result"]["isError"])
            self.assertEqual(blocked["result"]["structuredContent"]["code"], "read_only_query")

            # Read-only run_cypher succeeds.
            allowed = await server.handle_message(
                {
                    "jsonrpc": "2.0",
                    "id": 4,
                    "method": "tools/call",
                    "params": {"name": "run_cypher", "arguments": {"query": "MATCH (n) RETURN n"}},
                }
            )
            assert allowed is not None
            self.assertFalse(allowed["result"]["isError"])
            self.assertEqual(allowed["result"]["structuredContent"]["count"], 1)

        asyncio.run(scenario())

    def test_real_stdio_subprocess_jsonrpc(self) -> None:
        env = dict(os.environ)
        env["PYTHONPATH"] = str(Path(__file__).resolve().parents[1] / "src")
        requests = [
            {"jsonrpc": "2.0", "id": 1, "method": "initialize", "params": {}},
            {"jsonrpc": "2.0", "method": "notifications/initialized"},
            {"jsonrpc": "2.0", "id": 2, "method": "tools/list"},
            {
                "jsonrpc": "2.0",
                "id": 3,
                "method": "tools/call",
                "params": {"name": "run_cypher", "arguments": {"query": "CREATE (n:X)"}},
            },
            {
                "jsonrpc": "2.0",
                "id": 4,
                "method": "tools/call",
                "params": {"name": "create_entity", "arguments": {"type": "Person", "name": "Ada"}},
            },
        ]
        stdin_data = "\n".join(json.dumps(r) for r in requests) + "\n"
        proc = subprocess.run(
            [sys.executable, "-m", "tigermem.cli", "mcp"],
            input=stdin_data,
            text=True,
            capture_output=True,
            env=env,
            timeout=15,
            check=False,
        )
        self.assertEqual(proc.returncode, 0, msg=proc.stderr)
        replies = [json.loads(line) for line in proc.stdout.strip().splitlines()]
        self.assertEqual(len(replies), 4)
        self.assertEqual(replies[0]["result"]["serverInfo"]["name"], "tigermem")
        self.assertEqual(len(replies[1]["result"]["tools"]), len(READ_TOOLS))
        self.assertEqual(replies[2]["result"]["structuredContent"]["code"], "read_only_query")
        self.assertEqual(replies[3]["result"]["structuredContent"]["code"], "write_disabled")


if __name__ == "__main__":
    unittest.main()
