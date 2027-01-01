"""Unit tests for tigermem.retrieval."""

from __future__ import annotations

import asyncio
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "src"))

from tigermem.retrieval import (
    DEFAULT_SKIP_HUBS,
    bm25_scores,
    estimate_tokens,
    neighbors,
    neighbors_from_data,
    retrieve,
    retrieve_from_data,
    search,
    search_from_data,
    shortest_path,
    shortest_path_from_data,
    tokenize,
)


class _FakeEmbedder:
    """Deterministic bag-of-vectors embedder for unit tests (never paid API calls)."""

    def __init__(self, table: dict[str, list[float]]) -> None:
        self._table = table

    def embed(self, texts: list[str]) -> list[list[float]]:
        out: list[list[float]] = []
        for t in texts:
            low = t.lower()
            matched = [0.0, 0.0, 0.0]
            for key, vec in self._table.items():
                if key in low:
                    matched = [a + b for a, b in zip(matched, vec)]
            out.append(matched)
        return out


class _InMemoryStore:
    def __init__(self, nodes: list[dict], edges: list[dict]) -> None:
        self._nodes = nodes
        self._edges = edges

    async def match_nodes(self, ns: str, label: str | None = None) -> list[dict]:
        return [n for n in self._nodes if n.get("ns", ns) == ns and (label is None or n.get("label") == label)]

    async def match_edges(self, ns: str, current_only: bool = True) -> list[dict]:
        out = [e for e in self._edges if e.get("ns", ns) == ns]
        if current_only:
            out = [e for e in out if e.get("is_current", True) is not False]
        return out


def _sample_graph() -> tuple[list[dict], list[dict]]:
    nodes = [
        {"id": "person:alice", "type": "Person", "name": "Alice", "created_at": "2025-01-01T00:00:00Z"},
        {"id": "person:bob", "type": "Person", "name": "Bob", "created_at": "2025-01-01T00:00:00Z"},
        {"id": "org:acme", "type": "Org", "name": "Acme Corp", "created_at": "2025-01-01T00:00:00Z"},
        {"id": "org:beta", "type": "Org", "name": "Beta Labs", "created_at": "2025-06-01T00:00:00Z"},
        {
            "id": "sv:1:chunk:0",
            "label": "Chunk",
            "source_id": "doc-1",
            "chunk_id": "sv:1:chunk:0",
            "text": "Alice worked at Acme Corp in 2024.",
            "event_time": "2025-01-10T00:00:00Z",
        },
        {
            "id": "sv:2:chunk:0",
            "label": "Chunk",
            "source_id": "doc-2",
            "chunk_id": "sv:2:chunk:0",
            "text": "Alice joined Beta Labs in June 2025 for graph engineering.",
            "event_time": "2025-06-10T00:00:00Z",
        },
    ]
    edges = [
        {
            "id": "rel:alice_works_acme",
            "from_entity": "person:alice",
            "to_entity": "org:acme",
            "type": "WORKS_AT",
            "revision": 1,
            "is_current": False,
            "valid_from": "2024-01-01T00:00:00Z",
            "valid_to": "2025-06-01T00:00:00Z",
            "known_at": "2025-01-10T00:00:00Z",
            "source_id": "doc-1",
        },
        {
            "id": "rel:alice_works_beta",
            "from_entity": "person:alice",
            "to_entity": "org:beta",
            "type": "WORKS_AT",
            "revision": 1,
            "is_current": True,
            "valid_from": "2025-06-01T00:00:00Z",
            "valid_to": None,
            "known_at": "2025-06-10T00:00:00Z",
            "source_id": "doc-2",
        },
        {
            "id": "rel:bob_works_beta",
            "from_entity": "person:bob",
            "to_entity": "org:beta",
            "type": "WORKS_AT",
            "revision": 1,
            "is_current": True,
            "valid_from": "2025-03-01T00:00:00Z",
            "known_at": "2025-03-05T00:00:00Z",
            "source_id": "doc-2",
        },
    ]
    return nodes, edges


class RetrievalTests(unittest.TestCase):
    def test_tokenize_and_estimate(self) -> None:
        self.assertEqual(tokenize("Alice's Graph-DB v4.0!"), ["alice", "s", "graph", "db", "v4", "0"])
        self.assertEqual(estimate_tokens(""), 0)
        self.assertEqual(estimate_tokens("abcd"), 1)
        self.assertEqual(estimate_tokens("abcde"), 2)

    def test_bm25_deterministic_ranking(self) -> None:
        docs = [tokenize("alpha beta"), tokenize("alpha alpha alpha"), tokenize("gamma delta")]
        scores = bm25_scores(["alpha"], docs)
        self.assertGreater(scores[1], scores[0])
        self.assertEqual(scores[2], 0.0)

    def test_synonym_seeding_and_source_first_formatting(self) -> None:
        nodes, edges = _sample_graph()
        res = retrieve_from_data(
            "developer",
            nodes,
            edges,
            seeds="synonyms",
            synonyms={"developer": ["engineering"]},
            numbered=True,
            number_passages_only=True,
            explain=True,
        )
        self.assertEqual(res.tiers, {"seeds": "synonyms", "traversal": "bfs", "rerank": "off"})
        self.assertTrue(len(res.items) >= 1)
        self.assertEqual(res.items[0].kind, "source")
        self.assertIn("[1] SOURCE |", res.context)
        self.assertIsNotNone(res.items[0].score_parts)
        # Ensure graph lines are NOT numbered when number_passages_only=True.
        for line in res.context.splitlines():
            if "GRAPH |" in line:
                self.assertTrue(line.startswith("GRAPH |"))

    def test_embedder_seeding_and_reranking(self) -> None:
        nodes, edges = _sample_graph()
        embedder = _FakeEmbedder(
            {
                "alice": [1.0, 0.0, 0.0],
                "beta": [0.9, 0.1, 0.0],
                "acme": [0.0, 1.0, 0.0],
            }
        )
        res = retrieve_from_data(
            "alice",
            nodes,
            edges,
            seeds="embeddings",
            rerank="embeddings",
            embedder=embedder,
            explain=True,
        )
        self.assertEqual(res.tiers["seeds"], "embeddings")
        self.assertEqual(res.tiers["rerank"], "embeddings")
        self.assertTrue(any(item.id == "sv:2:chunk:0" for item in res.items))

        with self.assertRaises(ValueError):
            retrieve_from_data("alice", nodes, edges, seeds="embeddings")

    def test_bfs_dfs_ppr_traversals(self) -> None:
        nodes, edges = _sample_graph()
        for mode in ("bfs", "dfs", "ppr"):
            res = retrieve_from_data(
                "alice",
                nodes,
                edges,
                seeds="bm25",
                traversal=mode,
                rerank="lexical",
                depth=2,
                include_subgraph=True,
                explain=True,
            )
            self.assertEqual(res.tiers["traversal"], mode)
            self.assertIsNotNone(res.subgraph)
            self.assertTrue(len(res.items) > 0)

    def test_skip_hubs_threshold_default_50(self) -> None:
        self.assertEqual(DEFAULT_SKIP_HUBS, 50)
        nodes = [{"id": "hub:0", "type": "Hub", "name": "Central Hub"}]
        edges = []
        for i in range(52):
            nid = f"leaf:{i:02d}"
            nodes.append({"id": nid, "type": "Leaf", "name": f"Leaf {i}"})
            edges.append(
                {
                    "id": f"e:{i:02d}",
                    "from_entity": "hub:0",
                    "to_entity": nid,
                    "type": "LINKS",
                    "revision": 1,
                    "is_current": True,
                }
            )
        res = retrieve_from_data("Central Hub", nodes, edges, seeds="bm25", depth=2, skip_hubs=50)
        self.assertIn("hub:0", res.skipped_hubs)
        self.assertEqual(len(res.items), 0)

    def test_bitemporal_as_of_known_at_and_valid_window(self) -> None:
        nodes, edges = _sample_graph()

        # Current view: only alice->beta and bob->beta.
        cur = retrieve_from_data("Alice", nodes, edges, seeds="bm25", depth=1)
        cur_edges = {i.metadata["edge_id"] for i in cur.items if i.kind == "graph"}
        self.assertIn("rel:alice_works_beta", cur_edges)
        self.assertNotIn("rel:alice_works_acme", cur_edges)

        # as_of 2025-02-01: alice was at Acme, not Beta.
        hist = retrieve_from_data(
            "Alice", nodes, edges, seeds="bm25", depth=1, as_of="2025-02-01T00:00:00Z"
        )
        hist_edges = {i.metadata["edge_id"] for i in hist.items if i.kind == "graph"}
        self.assertIn("rel:alice_works_acme", hist_edges)
        self.assertNotIn("rel:alice_works_beta", hist_edges)

        # known_at 2025-02-01: Beta relation wasn't ingested yet.
        known = retrieve_from_data(
            "Alice", nodes, edges, seeds="bm25", depth=1, known_at="2025-02-01T00:00:00Z"
        )
        known_edges = {i.metadata["edge_id"] for i in known.items if i.kind == "graph"}
        self.assertIn("rel:alice_works_acme", known_edges)
        self.assertNotIn("rel:alice_works_beta", known_edges)

        # valid_mode="starts" window strictly inside 2025-05..2025-07.
        starts = retrieve_from_data(
            "Alice",
            nodes,
            edges,
            seeds="bm25",
            depth=1,
            include_invalidated=True,
            valid_from="2025-05-01T00:00:00Z",
            valid_to="2025-07-01T00:00:00Z",
            valid_mode="starts",
        )
        starts_edges = {i.metadata["edge_id"] for i in starts.items if i.kind == "graph"}
        self.assertEqual(starts_edges, {"rel:alice_works_beta"})

        # valid_mode="overlaps" includes bob->beta (started 2025-03) and alice->acme (ended 2025-06).
        overlaps = retrieve_from_data(
            "Alice",
            nodes,
            edges,
            seeds="bm25",
            depth=2,
            include_invalidated=True,
            valid_from="2025-05-01T00:00:00Z",
            valid_to="2025-07-01T00:00:00Z",
            valid_mode="overlaps",
        )
        overlaps_edges = {i.metadata["edge_id"] for i in overlaps.items if i.kind == "graph"}
        self.assertIn("rel:alice_works_acme", overlaps_edges)
        self.assertIn("rel:alice_works_beta", overlaps_edges)

    def test_budget_tokens_diversity_and_recency(self) -> None:
        nodes, edges = _sample_graph()
        res_budget = retrieve_from_data(
            "Alice", nodes, edges, seeds="bm25", budget_tokens=18, max_passages=1
        )
        self.assertLessEqual(res_budget.total_tokens, 18)
        self.assertLessEqual(sum(1 for i in res_budget.items if i.kind == "source"), 1)

        res_rec = retrieve_from_data(
            "Alice",
            nodes,
            edges,
            seeds="bm25",
            half_life_days=30.0,
            reference_time="2025-06-15T00:00:00Z",
            diversity=0.5,
            explain=True,
        )
        source_items = [i for i in res_rec.items if i.kind == "source"]
        self.assertEqual(source_items[0].id, "sv:2:chunk:0")

    def test_search_neighbors_shortest_path_and_async_store(self) -> None:
        nodes, edges = _sample_graph()
        hits = search_from_data("Alice", nodes, kind="entities", types=["Person"])
        self.assertEqual(hits[0].id, "person:alice")

        nbrs = neighbors_from_data("person:alice", edges, direction="out")
        self.assertEqual([n.entity_id for n in nbrs], ["org:beta"])

        path = shortest_path_from_data("person:alice", "person:bob", edges)
        self.assertTrue(path.found)
        self.assertEqual(path.nodes, ["person:alice", "org:beta", "person:bob"])
        self.assertEqual(path.hops, 2)

        store = _InMemoryStore(nodes, edges)
        async_res = asyncio.run(retrieve(store, "default", "Alice", seeds="bm25"))
        self.assertTrue(len(async_res.items) > 0)
        self.assertEqual(asyncio.run(search(store, "default", "Beta"))[0].id, "org:beta")
        self.assertEqual(len(asyncio.run(neighbors(store, "default", "person:alice"))), 1)
        self.assertTrue(asyncio.run(shortest_path(store, "default", "person:alice", "person:bob")).found)


if __name__ == "__main__":
    unittest.main()
