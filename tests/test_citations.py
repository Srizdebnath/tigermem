"""Unit tests for tigermem.citations."""

from __future__ import annotations

import asyncio
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "src"))

from tigermem.citations import check_answerable, check_answerable_from_data, check_citations


class _InMemoryStore:
    def __init__(self, nodes: list[dict], edges: list[dict]) -> None:
        self._nodes = nodes
        self._edges = edges

    async def match_nodes(self, ns: str, label: str | None = None) -> list[dict]:
        return list(self._nodes)

    async def match_edges(self, ns: str, current_only: bool = True) -> list[dict]:
        return [e for e in self._edges if not current_only or e.get("is_current", True) is not False]


class CitationsTests(unittest.TestCase):
    def test_answerable_connected_and_disconnected(self) -> None:
        nodes = [
            {"id": "person:alice", "type": "Person", "name": "Alice"},
            {"id": "org:acme", "type": "Org", "name": "Acme"},
            {"id": "org:mars", "type": "Org", "name": "Mars"},
        ]
        edges = [
            {
                "id": "r1",
                "from_entity": "person:alice",
                "to_entity": "org:acme",
                "type": "WORKS_AT",
                "is_current": True,
            }
        ]
        ok = check_answerable_from_data("Where does Alice work at Acme?", nodes, edges, depth=2)
        self.assertTrue(ok.answerable)
        self.assertTrue(ok.connected)
        self.assertIn("alice", ok.matched_terms)
        self.assertIn("acme", ok.matched_terms)

        disconn = check_answerable_from_data(
            "How is Alice related to Mars?", nodes, edges, terms=["alice", "mars"], depth=2
        )
        self.assertFalse(disconn.answerable)
        self.assertFalse(disconn.connected)
        self.assertEqual(len(disconn.components), 2)

        store = _InMemoryStore(nodes, edges)
        async_report = asyncio.run(
            check_answerable(store, "default", "Alice Acme", terms=["alice", "acme"])
        )
        self.assertTrue(async_report.answerable)

    def test_answerable_with_synonyms(self) -> None:
        nodes = [{"id": "org:tg", "type": "Org", "name": "TigerGraph"}]
        report = check_answerable_from_data(
            "Tell me about TG", nodes, [], terms=["tg"], synonyms={"tigergraph": ["tg"]}
        )
        self.assertTrue(report.answerable)
        self.assertEqual(report.coverage, 1.0)

    def test_check_citations_valid_invalid_and_overlap(self) -> None:
        evidence = [
            {"quote": "Alice joined Beta Labs in June 2025."},
            {"quote": "Beta Labs uses TigerGraph Savanna Cloud."},
        ]
        good = check_citations(
            "Alice joined Beta Labs [1]. It uses TigerGraph [2].",
            evidence,
            require_citations=True,
            check_overlap=True,
        )
        self.assertTrue(good.valid)
        self.assertEqual(good.valid_indices, [1, 2])
        self.assertEqual(good.invalid_indices, [])
        self.assertEqual(good.unused_indices, [])
        self.assertEqual(good.coverage, 1.0)

        bad_idx = check_citations("Claim [1, 3].", evidence)
        self.assertFalse(bad_idx.valid)
        self.assertEqual(bad_idx.invalid_indices, [3])
        self.assertEqual(bad_idx.unused_indices, [2])

        missing = check_citations("Uncited claim.", evidence, require_citations=True)
        self.assertFalse(missing.valid)
        self.assertEqual(missing.issues[0].code, "missing_citations")

        no_overlap = check_citations("Bananas grow quickly [1].", evidence, check_overlap=True)
        self.assertFalse(no_overlap.valid)
        self.assertEqual(no_overlap.issues[0].code, "unsupported_citation")


if __name__ == "__main__":
    unittest.main()
