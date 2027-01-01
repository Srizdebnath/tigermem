"""Offline Python quickstart for TigerMem using SQLiteStore."""

from __future__ import annotations

import asyncio
import json

from tigermem.client import TigerMem
from tigermem.stores.sqlite import SQLiteStore


async def main() -> None:
    store = SQLiteStore(":memory:")
    async with TigerMem(store, ns="quickstart", preset="light") as mem:
        alice = (
            await mem.entities.create(
                "Person",
                "Alice",
                aliases=["Alice Chen"],
                properties={"role": "Principal Engineer"},
            )
        )["entity"]
        acme = (
            await mem.entities.create(
                "Organization",
                "Acme",
                properties={"domain": "graph-ai"},
            )
        )["entity"]
        rel = (
            await mem.relations.create(
                alice["id"],
                "WORKS_AT",
                acme["id"],
                properties={"team": "Platform"},
                event_time="2025-01-15T00:00:00Z",
            )
        )["relation"]

        found = await mem.entities.find("Alice")
        relations = await mem.relations.list(from_id=alice["id"])

        print(
            json.dumps(
                {
                    "created_entity_ids": [alice["id"], acme["id"]],
                    "created_relation_id": rel["id"],
                    "found_entities": len(found),
                    "active_relations": len(relations["items"]),
                },
                indent=2,
            )
        )


if __name__ == "__main__":
    asyncio.run(main())
