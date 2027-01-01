"""Tests for typed resources, TigerMem client, and SyncTigerMem wrapper."""

from __future__ import annotations

import asyncio
import unittest

from test_ops import InMemoryGraphStore

from tigermem.client import SyncTigerMem, TigerMem
from tigermem.errors import ValidationError


class TestResourcesAndClient(unittest.TestCase):
    def test_async_client_end_to_end(self) -> None:
        async def run() -> None:
            store = InMemoryGraphStore()
            async with TigerMem(store, ns="demo", preset="balanced", max_tier="balanced") as g:  # type: ignore[arg-type]
                self.assertEqual(g.tiers["extraction"], "spacy")
                self.assertEqual(g.tiers["contradiction"], "warn")

                a = (await g.entities.create("Person", "Alice", aliases=["Ali"]))["entity"]["id"]
                b = (await g.entities.create("Company", "TigerGraph"))["entity"]["id"]
                found = await g.entities.find("Ali")
                self.assertEqual(len(found), 1)
                self.assertEqual(found[0]["id"], a)

                rel = (await g.relations.create(a, "WORKS_AT", b, properties={"role": "eng"}))["relation"]
                self.assertEqual((await g.relations.get(rel["id"]))["type"], "WORKS_AT")

                retyped = await g.entities.retype(a, "Engineer")
                self.assertEqual(retyped["rewritten_edges"], 1)
                new_a = retyped["new_id"]

                # Maintenance operations
                doc = await g.maintenance.doctor()
                self.assertTrue(doc["ok"])
                self.assertEqual(doc["total_nodes"], 2)

                mig = await g.maintenance.migrate_attributes(defaults={"source": "seed"})
                self.assertEqual(mig["modified"], 2)

                dec = await g.maintenance.decay(half_life_days=30.0, now="2030-01-01T00:00:00Z")
                self.assertEqual(dec["updated"], 2)

                # Read-only Cypher guard enforced at client boundary
                rows = await g.run_cypher("MATCH (n) RETURN n LIMIT 5")
                self.assertEqual(len(rows), 1)
                with self.assertRaises(ValidationError) as ctx:
                    await g.run_cypher("MATCH (n) DETACH DELETE n")
                self.assertEqual(ctx.exception.code, "read_only_query")

                # Clean up
                await g.entities.delete(new_a)
                await g.entities.delete(b)
                self.assertEqual((await g.entities.list())["total"], 0)

        asyncio.run(run())

    def test_sync_client_wrapper(self) -> None:
        store = InMemoryGraphStore()
        with SyncTigerMem(store, ns="sync-demo") as g:  # type: ignore[arg-type]
            alice = g.entities.create("Person", "Alice")["entity"]["id"]
            fetched = g.entities.get(alice)
            self.assertIsNotNone(fetched)
            self.assertEqual(fetched["name"], "Alice")
            self.assertTrue(g.maintenance.doctor()["ok"])


if __name__ == "__main__":
    unittest.main()
