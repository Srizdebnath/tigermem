"""Unit tests for tigermem._diff."""

from __future__ import annotations

import asyncio
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "src"))

from tigermem._diff import graph_diff, graph_diff_from_data


class _InMemoryStore:
    def __init__(self, nodes: list[dict], edges: list[dict]) -> None:
        self._nodes = nodes
        self._edges = edges

    async def match_nodes(self, ns: str, label: str | None = None) -> list[dict]:
        return list(self._nodes)

    async def match_edges(self, ns: str, current_only: bool = True) -> list[dict]:
        return list(self._edges)


class DiffTests(unittest.TestCase):
    def test_diff_window_entity_filter_and_timeline(self) -> None:
        nodes = [
            {
                "id": "person:alice",
                "type": "Person",
                "name": "Alice",
                "created_at": "2025-01-01T00:00:00Z",
                "updated_at": "2025-03-05T00:00:00Z",
            },
            {
                "id": "org:beta",
                "type": "Org",
                "name": "Beta",
                "created_at": "2025-03-02T00:00:00Z",
            },
        ]
        edges = [
            {
                "id": "rel:1",
                "from_entity": "person:alice",
                "to_entity": "org:acme",
                "type": "WORKS_AT",
                "revision": 1,
                "is_current": False,
                "known_at": "2025-01-10T00:00:00Z",
                "valid_to": "2025-03-10T00:00:00Z",
            },
            {
                "id": "rel:2",
                "from_entity": "person:alice",
                "to_entity": "org:beta",
                "type": "WORKS_AT",
                "revision": 1,
                "is_current": True,
                "known_at": "2025-03-12T00:00:00Z",
            },
            {
                "id": "rel:3",
                "from_entity": "person:bob",
                "to_entity": "org:beta",
                "type": "WORKS_AT",
                "revision": 2,
                "is_current": True,
                "known_at": "2025-03-15T00:00:00Z",
            },
        ]

        res = graph_diff_from_data(
            nodes,
            edges,
            since="2025-03-01T00:00:00Z",
            until="2025-03-31T00:00:00Z",
            timeline=True,
        )
        self.assertEqual([n["id"] for n in res.added_nodes], ["org:beta"])
        self.assertEqual([n["id"] for n in res.modified_nodes], ["person:alice"])
        self.assertEqual([e["id"] for e in res.added_edges], ["rel:2"])
        self.assertEqual([e["id"] for e in res.modified_edges], ["rel:3"])
        self.assertEqual([e["id"] for e in res.retired_edges], ["rel:1"])
        self.assertEqual(len(res.timeline), 5)
        self.assertEqual(
            [ev.timestamp_ms for ev in res.timeline],
            sorted(ev.timestamp_ms for ev in res.timeline),
        )

        # Entity filter restricts results to Alice's node and incident edges.
        alice_only = graph_diff_from_data(
            nodes,
            edges,
            since="2025-03-01T00:00:00Z",
            entity="person:alice",
        )
        self.assertEqual(alice_only.added_nodes, [])
        self.assertEqual([n["id"] for n in alice_only.modified_nodes], ["person:alice"])
        self.assertEqual([e["id"] for e in alice_only.added_edges], ["rel:2"])
        self.assertEqual([e["id"] for e in alice_only.retired_edges], ["rel:1"])
        self.assertEqual(alice_only.modified_edges, [])

        # Async store wrapper.
        store = _InMemoryStore(nodes, edges)
        async_res = asyncio.run(
            graph_diff(store, "default", since="2025-03-01T00:00:00Z", limit=2)
        )
        self.assertTrue(async_res.truncated)


if __name__ == "__main__":
    unittest.main()
