"""Contract tests for SQLiteStore and (when configured) live Savanna Cloud TigerGraphStore."""

from __future__ import annotations

import asyncio
import os
import tempfile
import unittest

from helpers import make_live_tg_store_if_configured, make_sqlite_store
from tigermem.stores._docrows import StoreError, ValidationError, decode_doc, encode_doc
from tigermem.testing import run_store_contract


class StoreContractTests(unittest.TestCase):
    def test_sqlite_memory_contract(self) -> None:
        asyncio.run(run_store_contract(make_sqlite_store))

    def test_sqlite_file_wal_contract(self) -> None:
        with tempfile.TemporaryDirectory() as tmpdir:
            db_path = os.path.join(tmpdir, "tigermem.sqlite3")
            asyncio.run(run_store_contract(lambda: make_sqlite_store(db_path)))

    def test_doc_corruption_detection(self) -> None:
        encoded = encode_doc({"b": 2, "a": 1})
        self.assertEqual(encoded, '{"a":1,"b":2}')
        self.assertEqual(decode_doc(encoded), {"a": 1, "b": 2})

        with self.assertRaises(StoreError) as ctx:
            decode_doc("{not-valid-json", context="test")
        self.assertEqual(ctx.exception.code, "store_error")

        with self.assertRaises(StoreError) as ctx2:
            decode_doc("[1,2,3]", context="test")
        self.assertEqual(ctx2.exception.code, "store_error")

        with self.assertRaises(ValidationError) as ctx3:
            encode_doc({"x": float("nan")})
        self.assertEqual(ctx3.exception.code, "invalid_input")

    def test_sqlite_run_cypher_guard_and_unsupported(self) -> None:
        async def _run() -> None:
            store = await make_sqlite_store()
            try:
                with self.assertRaises(ValidationError) as ctx:
                    await store.run_cypher("MATCH (n) DELETE n")
                self.assertEqual(ctx.exception.code, "read_only_query")

                with self.assertRaises(StoreError) as ctx2:
                    await store.run_cypher("MATCH (n) RETURN n LIMIT 5")
                self.assertEqual(ctx2.exception.code, "unsupported_operation")
            finally:
                await store.close()

        asyncio.run(_run())

    def test_live_savanna_cloud_contract(self) -> None:
        if not os.environ.get("TIGERMEM_TG_HOST"):
            self.skipTest("Set TIGERMEM_TG_HOST to run live Savanna Cloud contract tests.")

        async def _factory():
            store = await make_live_tg_store_if_configured()
            assert store is not None
            return store

        asyncio.run(run_store_contract(_factory))


if __name__ == "__main__":
    unittest.main()
