"""Unit tests for tigermem.cli."""

from __future__ import annotations

import io
import json
import sys
import tempfile
import unittest
from contextlib import redirect_stdout
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from tigermem.cli import SUPPORTED_AGENTS, build_parser, main
from tigermem.runtime import GraphSettings, register_store, unregister_store


class _DummyStore:
    def __init__(self, settings: GraphSettings) -> None:
        self.settings = settings
        self.initialized = False
        self.closed = False

    async def initialize(self) -> None:
        self.initialized = True

    async def close(self) -> None:
        self.closed = True


class TestCLI(unittest.TestCase):
    def _run_capture(self, argv: list[str]) -> tuple[int, str]:
        buf = io.StringIO()
        with redirect_stdout(buf):
            code = main(argv)
        return code, buf.getvalue()

    def test_parser_covers_all_core_commands(self) -> None:
        parser = build_parser()
        for argv in (
            ["doctor"],
            ["init", "--dry-run"],
            ["install", "claude", "--dry-run"],
            ["insert", "text", "--source-id", "s1", "--text", "hello"],
            ["retrieve", "hello"],
            ["search", "hello"],
            ["diff", "--since", "2025-01-01"],
            ["entity", "list"],
            ["relation", "list"],
            ["preference", "list"],
            ["decision", "list"],
            ["source", "list"],
            ["maintenance", "doctor"],
            ["mcp", "--tools", "write"],
        ):
            args = parser.parse_args(argv)
            self.assertIsNotNone(args.command)

    def test_init_writes_env_template(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            env_path = Path(tmp) / ".env"
            code, out = self._run_capture(["--namespace", "proj", "init", "--path", str(env_path)])
            self.assertEqual(code, 0)
            payload = json.loads(out)
            self.assertTrue(payload["created"])
            text = env_path.read_text(encoding="utf-8")
            self.assertIn("TIGERMEM_NAMESPACE=proj", text)
            self.assertIn("TIGERMEM_TG_HOST=", text)

            # Second run without --force refuses to overwrite.
            code2, _ = self._run_capture(["init", "--path", str(env_path)])
            self.assertEqual(code2, 1)

    def test_install_all_agents_and_merges_existing_config(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            for agent in SUPPORTED_AGENTS:
                target = Path(tmp) / f"{agent}.json"
                if agent == "claude":
                    target.write_text(json.dumps({"mcpServers": {"other": {"command": "x"}}}), encoding="utf-8")
                code, out = self._run_capture(
                    ["install", agent, "--tools", "write", "--config-path", str(target)]
                )
                self.assertEqual(code, 0)
                self.assertTrue(json.loads(out)["installed"])
                saved = json.loads(target.read_text(encoding="utf-8"))
                root_key = "servers" if agent == "vscode" else "mcpServers"
                self.assertIn("tigermem", saved[root_key])
                self.assertIn("--tools", saved[root_key]["tigermem"]["args"])
                if agent == "claude":
                    self.assertIn("other", saved["mcpServers"])

    def test_doctor_with_registered_store(self) -> None:
        seen: list[_DummyStore] = []

        def factory(settings: GraphSettings) -> _DummyStore:
            s = _DummyStore(settings)
            seen.append(s)
            return s

        register_store("sqlite_doc_test", factory)
        try:
            code, out = self._run_capture(["--store", "sqlite_doc_test", "doctor"])
            self.assertEqual(code, 0)
            payload = json.loads(out)
            self.assertTrue(payload["ok"])
            self.assertTrue(payload["checks"]["initialize"]["ok"])
            self.assertTrue(seen[0].initialized)
            self.assertTrue(seen[0].closed)
        finally:
            unregister_store("sqlite_doc_test")


if __name__ == "__main__":
    unittest.main()
