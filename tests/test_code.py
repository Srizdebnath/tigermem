"""Tests for code graph indexer, parser, SCIP loader, and GSQL accelerators."""

from __future__ import annotations

import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[1]
SRC_DIR = REPO_ROOT / "src"
if str(SRC_DIR) not in sys.path:
    sys.path.insert(0, str(SRC_DIR))

from tigermem.code import (
    CodeParseError,
    at_commit,
    available_parsers,
    code_endpoints,
    code_impact,
    code_unused,
    index_code,
    load_scip_index,
    load_scip_json,
    load_scip_protobuf,
    parse_file,
    parse_python_ast,
    supported_languages,
)
from tigermem.sync import PathContainmentError


class TestCodeGraph(unittest.TestCase):
    def test_eighteen_languages_defined(self) -> None:
        langs = supported_languages()
        self.assertEqual(len(langs), 18)
        for expected in (
            "python",
            "typescript",
            "tsx",
            "javascript",
            "go",
            "rust",
            "java",
            "kotlin",
            "scala",
            "c",
            "cpp",
            "csharp",
            "ruby",
            "php",
            "swift",
            "bash",
            "lua",
            "elixir",
        ):
            self.assertIn(expected, langs)
            self.assertTrue(langs[expected].extensions)

        status = available_parsers()
        self.assertEqual(status["python"], "stdlib_ast")

    def test_python_ast_parser_extracts_symbols_edges_routes_and_tests(self) -> None:
        source = '''
import os
from pathlib import Path

class BaseService:
    pass

class UserService(BaseService):
    def get_user(self, user_id):
        return helper_load(user_id)

def helper_load(user_id):
    return {"id": user_id}

@app.get("/users/{user_id}")
async def fetch_user(user_id):
    svc = UserService()
    return svc.get_user(user_id)

def test_fetch_user():
    assert helper_load(1)["id"] == 1
'''
        parsed = parse_python_ast(source, "app/users.py")
        self.assertEqual(parsed.parser, "stdlib_ast")
        sym_names = {s.name for s in parsed.symbols}
        self.assertTrue({"BaseService", "UserService", "get_user", "helper_load", "fetch_user", "test_fetch_user"} <= sym_names)
        self.assertIn("os", parsed.imports)
        self.assertIn("pathlib.Path", parsed.imports)

        edge_types = {e.edge_type for e in parsed.edges}
        self.assertTrue({"IMPORTS", "EXTENDS", "CALLS", "CONSTRUCTS", "EXPOSES", "TESTS"} <= edge_types)

        self.assertEqual(len(parsed.endpoints), 1)
        ep = parsed.endpoints[0]
        self.assertEqual(ep.method, "GET")
        self.assertEqual(ep.path, "/users/{user_id}")
        self.assertEqual(ep.handler_name, "fetch_user")

    def test_tree_sitter_missing_package_error_for_non_python(self) -> None:
        status = available_parsers()
        if status.get("go") == "unavailable":
            with self.assertRaises(CodeParseError) as ctx:
                parse_file("main.go", source="package main\nfunc main() {}\n")
            self.assertEqual(ctx.exception.code, "missing_package")
            self.assertIn("tigermem[code]", ctx.exception.hint)

    def test_index_impact_unused_endpoints_and_gsql_fallback(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / "core.py").write_text(
                "def db_query(sql):\n"
                "    return sql\n\n"
                "def unused_helper():\n"
                "    return 42\n",
                encoding="utf-8",
            )
            (root / "service.py").write_text(
                "from core import db_query\n\n"
                "def load_account(acct_id):\n"
                "    return db_query(f'SELECT {acct_id}')\n",
                encoding="utf-8",
            )
            (root / "api.py").write_text(
                "from service import load_account\n\n"
                "@router.post('/accounts')\n"
                "def create_account():\n"
                "    return load_account(1)\n",
                encoding="utf-8",
            )

            graph = index_code(root)
            self.assertEqual(graph.summary()["files"], 3)
            self.assertEqual(graph.summary()["endpoints"], 1)

            # Downstream impact from create_account -> load_account -> db_query.
            down = code_impact(graph, "create_account", direction="downstream", max_depth=3)
            self.assertEqual(down.engine, "sdk")
            down_names = {i.name for i in down.impacted}
            self.assertIn("load_account", down_names)
            self.assertIn("db_query", down_names)

            # Upstream impact from db_query -> load_account -> create_account.
            up = code_impact(graph, "db_query", direction="upstream", max_depth=3)
            up_names = {i.name for i in up.impacted}
            self.assertIn("load_account", up_names)
            self.assertIn("create_account", up_names)

            # Unused symbols finds unused_helper, ignores exposed endpoint handler create_account.
            unused_names = {s.name for s in code_unused(graph)}
            self.assertIn("unused_helper", unused_names)
            self.assertNotIn("create_account", unused_names)
            self.assertNotIn("db_query", unused_names)

            # Endpoints filter.
            eps = code_endpoints(graph, method="POST", path_prefix="/acc")
            self.assertEqual(len(eps), 1)
            self.assertEqual(eps[0].path, "/accounts")

            # GSQL accelerator path when available.
            def gsql_ok(name: str, params: dict) -> dict:
                self.assertEqual(name, "tm_impact")
                return {
                    "impacted": [
                        {
                            "node_id": "sym:core.py::db_query",
                            "label": "CodeSymbol",
                            "depth": 2,
                            "via_edge_type": "CALLS",
                            "via_from": "sym:service.py::load_account",
                        }
                    ]
                }

            via_gsql = code_impact(graph, "create_account", gsql_runner=gsql_ok)
            self.assertEqual(via_gsql.engine, "gsql")
            self.assertEqual(len(via_gsql.impacted), 1)

            # Automatic SDK fallback when GSQL query is not installed.
            def gsql_missing(name: str, params: dict) -> dict:
                raise RuntimeError("query tm_impact is not installed")

            fallback = code_impact(graph, "create_account", gsql_runner=gsql_missing)
            self.assertEqual(fallback.engine, "sdk")
            self.assertIn("not installed", fallback.fallback_reason or "")
            self.assertIn("load_account", {i.name for i in fallback.impacted})

            # Workspace containment on index_code.
            with tempfile.TemporaryDirectory() as other:
                with self.assertRaises(PathContainmentError):
                    index_code(other, workspace_root=root)

            # Export graph facts format sanity.
            facts = graph.to_graph_facts()
            self.assertTrue(len(facts["entities"]) >= 4)
            self.assertTrue(len(facts["relations"]) >= 2)

    def test_at_commit_indexes_historical_git_snapshot(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            subprocess.run(["git", "init", str(root)], check=True, capture_output=True)
            subprocess.run(["git", "-C", str(root), "config", "user.email", "test@tigermem.dev"], check=True)
            subprocess.run(["git", "-C", str(root), "config", "user.name", "TigerMem Test"], check=True)

            (root / "mod.py").write_text("def v1_func():\n    return 1\n", encoding="utf-8")
            subprocess.run(["git", "-C", str(root), "add", "."], check=True)
            subprocess.run(["git", "-C", str(root), "commit", "-m", "v1"], check=True, capture_output=True)
            c1 = subprocess.run(
                ["git", "-C", str(root), "rev-parse", "HEAD"], check=True, capture_output=True, text=True
            ).stdout.strip()

            (root / "mod.py").write_text("def v2_func():\n    return 2\n", encoding="utf-8")
            subprocess.run(["git", "-C", str(root), "add", "."], check=True)
            subprocess.run(["git", "-C", str(root), "commit", "-m", "v2"], check=True, capture_output=True)

            g1 = at_commit(root, c1)
            g2 = at_commit(root, "HEAD")
            self.assertEqual(g1.commit, c1)
            self.assertEqual({s.name for s in g1.symbols.values()}, {"v1_func"})
            self.assertEqual({s.name for s in g2.symbols.values()}, {"v2_func"})

    def test_scip_json_loader_and_protobuf_missing_package(self) -> None:
        scip_payload = {
            "metadata": {"tool_info": {"name": "scip-python", "version": "0.6"}, "project_root": "/repo"},
            "documents": [
                {
                    "relative_path": "pkg/a.py",
                    "language": "python",
                    "symbols": [{"symbol": "scip-python python pkg 1.0 pkg/a.py/Foo#", "kind": 7}],
                    "occurrences": [
                        {"symbol": "scip-python python pkg 1.0 pkg/a.py/Foo#", "range": [2, 6, 9], "symbol_roles": 1}
                    ],
                },
                {
                    "relative_path": "pkg/b.py",
                    "language": "python",
                    "occurrences": [
                        {"symbol": "scip-python python pkg 1.0 pkg/a.py/Foo#", "range": [0, 0, 3], "symbol_roles": 2},
                        {"symbol": "scip-python python pkg 1.0 pkg/a.py/Foo#", "range": [5, 4, 7], "symbol_roles": 8},
                    ],
                },
            ],
        }
        with tempfile.TemporaryDirectory() as tmp:
            jpath = Path(tmp) / "index.json"
            jpath.write_text(json.dumps(scip_payload), encoding="utf-8")
            scip_data = load_scip_json(jpath)
            self.assertEqual(scip_data.tool_name, "scip-python")
            self.assertEqual(scip_data.symbol_count, 1)
            self.assertEqual(scip_data.edge_count, 2)
            # Cross-file reference resolved to pkg/a.py::Foo.
            refs = [e for e in scip_data.files["pkg/b.py"].edges if e.edge_type == "REFERENCES"]
            self.assertEqual(refs[0].to_id, "sym:pkg/a.py::Foo")

            # Auto-dispatch works on .json.
            self.assertEqual(load_scip_index(jpath).symbol_count, 1)

            # Protobuf binary index fails cleanly with missing_package when protobuf/scip_pb2 absent.
            pb_path = Path(tmp) / "index.scip"
            pb_path.write_bytes(b"\x00\x01")
            try:
                load_scip_protobuf(pb_path)
            except CodeParseError as exc:
                self.assertEqual(exc.code, "missing_package")

    def test_gsql_accelerator_files_sanity(self) -> None:
        qdir = REPO_ROOT / "gsql" / "queries"
        expected_queries = {
            "tm_ppr.gsql": "CREATE OR REPLACE DISTRIBUTED QUERY tm_ppr",
            "tm_impact.gsql": "CREATE OR REPLACE DISTRIBUTED QUERY tm_impact",
            "tm_vector_search.gsql": "CREATE OR REPLACE DISTRIBUTED QUERY tm_vector_search",
        }
        for fname, header in expected_queries.items():
            path = qdir / fname
            self.assertTrue(path.exists(), f"Missing {fname}")
            text = path.read_text(encoding="utf-8")
            self.assertIn(header, text)
            self.assertIn("TMNode", text)
            self.assertIn("TMEdge", text)
            # Balanced braces check for basic GSQL syntax sanity.
            self.assertEqual(text.count("{"), text.count("}"), f"Unbalanced braces in {fname}")
            self.assertEqual(text.count("("), text.count(")"), f"Unbalanced parens in {fname}")


if __name__ == "__main__":
    unittest.main()
