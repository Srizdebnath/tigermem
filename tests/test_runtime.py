"""Unit tests for tigermem.runtime."""

from __future__ import annotations

import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from tigermem.runtime import (
    REDACTED,
    GraphSettings,
    create_store,
    redact_secrets,
    register_store,
    registered_stores,
    unregister_store,
)


class TestGraphSettings(unittest.TestCase):
    def test_defaults(self) -> None:
        settings = GraphSettings.from_env(env={})
        self.assertEqual(settings.store, "sqlite")
        self.assertEqual(settings.namespace, "default")
        self.assertEqual(settings.level, "balanced")
        self.assertIsNone(settings.max_tier)
        self.assertEqual(settings.schema_mode, "warn")
        self.assertEqual(settings.tg_port, 443)
        self.assertTrue(settings.tg_verify_ssl)
        self.assertEqual(settings.sqlite_path, ":memory:")
        self.assertEqual(settings.mcp_tools, "read")

    def test_env_loading_and_auto_tigergraph(self) -> None:
        env = {
            "TIGERMEM_TG_HOST": "https://example.tgcloud.io",
            "TIGERMEM_TG_GRAPH": "MemoryGraph",
            "TIGERMEM_TG_TOKEN": "super-secret-token-123",
            "TIGERMEM_TG_SECRET": "super-secret-456",
            "TIGERMEM_NAMESPACE": "project-a",
            "TIGERMEM_LEVEL": "light",
            "TIGERMEM_TG_VERIFY_SSL": "false",
            "TIGERMEM_TG_PORT": "8443",
            "TIGERMEM_MCP_TOOLS": "write",
            "TIGERMEM_MAX_ROWS": "250",
        }
        settings = GraphSettings.from_env(env=env)
        self.assertEqual(settings.store, "tigergraph")
        self.assertEqual(settings.namespace, "project-a")
        self.assertEqual(settings.level, "light")
        self.assertEqual(settings.tg_port, 8443)
        self.assertFalse(settings.tg_verify_ssl)
        self.assertEqual(settings.mcp_tools, "write")
        self.assertEqual(settings.max_rows, 250)
        settings.validate_for_store()

    def test_overrides_win_and_none_is_ignored(self) -> None:
        env = {"TIGERMEM_NAMESPACE": "from-env", "TIGERMEM_LEVEL": "max"}
        settings = GraphSettings.from_env(env=env, namespace=None, level="light")
        self.assertEqual(settings.namespace, "from-env")
        self.assertEqual(settings.level, "light")

    def test_credentials_redacted_in_repr_str_and_safe_dict(self) -> None:
        token = "tok_live_very_secret_value"
        secret = "sec_live_very_secret_value"
        settings = GraphSettings(
            store="tigergraph",
            tg_host="https://example.tgcloud.io",
            tg_graph="G",
            tg_token=token,
            tg_secret=secret,
        )
        self.assertNotIn(token, repr(settings))
        self.assertNotIn(secret, repr(settings))
        self.assertNotIn(token, str(settings))
        self.assertNotIn(secret, str(settings))
        safe = settings.to_safe_dict()
        self.assertEqual(safe["tg_token"], REDACTED)
        self.assertEqual(safe["tg_secret"], REDACTED)
        self.assertEqual(
            redact_secrets(f"auth failed for {token} and {secret}", settings),
            f"auth failed for {REDACTED} and {REDACTED}",
        )

    def test_validation_rejects_bad_values(self) -> None:
        with self.assertRaises(ValueError):
            GraphSettings(store="unknown")
        with self.assertRaises(ValueError):
            GraphSettings(level="ultra")
        with self.assertRaises(ValueError):
            GraphSettings(tg_port=70000)
        with self.assertRaises(ValueError):
            GraphSettings(tg_timeout=0)
        with self.assertRaises(ValueError):
            GraphSettings(namespace="x" * 1025)
        with self.assertRaises(ValueError):
            GraphSettings.from_env(env={}, bogus_key="1")

    def test_tigergraph_validate_for_store(self) -> None:
        settings = GraphSettings(store="tigergraph", tg_host="https://example.tgcloud.io")
        with self.assertRaises(ValueError) as ctx:
            settings.validate_for_store()
        self.assertIn("TIGERMEM_TG_GRAPH", str(ctx.exception))
        self.assertIn("TIGERMEM_TG_TOKEN", str(ctx.exception))

    def test_store_registry_factory(self) -> None:
        created: dict[str, object] = {}

        def custom_factory(s: GraphSettings) -> dict[str, str]:
            created["ns"] = s.namespace
            return {"kind": "custom", "ns": s.namespace}

        register_store("custom_mem", custom_factory)
        try:
            self.assertIn("custom_mem", registered_stores())
            settings = GraphSettings(store="custom_mem", namespace="demo")
            store = create_store(settings)
            self.assertEqual(store, {"kind": "custom", "ns": "demo"})
            self.assertEqual(created["ns"], "demo")
        finally:
            unregister_store("custom_mem")


if __name__ == "__main__":
    unittest.main()
