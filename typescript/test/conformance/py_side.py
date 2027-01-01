"""Python side of the Phase 5 byte-for-byte Py/TS conformance suite."""

from __future__ import annotations

import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[3] / "src"))

from tigermem._diff import graph_diff_from_data
from tigermem.citations import check_answerable_from_data, check_citations
from tigermem.retrieval import (
    neighbors_from_data,
    retrieve_from_data,
    search_from_data,
    shortest_path_from_data,
)

NODES = [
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

EDGES = [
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


def _normalize_for_json(value: object) -> object:
    if isinstance(value, bool):
        return value
    if isinstance(value, float):
        rounded = round(value, 6)
        if rounded == 0.0:
            return 0
        return int(rounded) if rounded.is_integer() else rounded
    if isinstance(value, list):
        return [_normalize_for_json(v) for v in value]
    if isinstance(value, dict):
        return {k: _normalize_for_json(v) for k, v in value.items()}
    return value


def main() -> None:
    ret_bfs = retrieve_from_data(
        "Alice",
        NODES,
        EDGES,
        seeds="bm25",
        traversal="bfs",
        rerank="lexical",
        depth=2,
        numbered=True,
        number_passages_only=True,
        explain=True,
    )
    ret_ppr = retrieve_from_data(
        "developer",
        NODES,
        EDGES,
        seeds="synonyms",
        synonyms={"developer": ["engineering"]},
        traversal="ppr",
        depth=2,
        half_life_days=30.0,
        reference_time="2025-06-15T00:00:00Z",
        explain=True,
    )
    ret_hist = retrieve_from_data(
        "Alice",
        NODES,
        EDGES,
        seeds="bm25",
        depth=1,
        as_of="2025-02-01T00:00:00Z",
    )
    hits = search_from_data("Alice", NODES, kind="entities")
    nbrs = neighbors_from_data("person:alice", EDGES, direction="out")
    path = shortest_path_from_data("person:alice", "person:bob", EDGES)
    ans = check_answerable_from_data("Alice Beta", NODES, EDGES, terms=["alice", "beta"])
    cite = check_citations(
        "Alice joined Beta Labs [1].",
        [{"quote": "Alice joined Beta Labs in June 2025."}],
        require_citations=True,
        check_overlap=True,
    )
    diff = graph_diff_from_data(
        NODES,
        EDGES,
        since="2025-05-01T00:00:00Z",
        until="2025-07-01T00:00:00Z",
        timeline=True,
    )

    payload = {
        "answerable": ans.to_dict(),
        "citations": cite.to_dict(),
        "diff_summary": {
            "added_edges": [e["id"] for e in diff.added_edges],
            "added_nodes": [n["id"] for n in diff.added_nodes],
            "modified_edges": [e["id"] for e in diff.modified_edges],
            "modified_nodes": [n["id"] for n in diff.modified_nodes],
            "retired_edges": [e["id"] for e in diff.retired_edges],
            "timeline_ids": [ev.id for ev in diff.timeline],
        },
        "neighbors": [n.entity_id for n in nbrs],
        "retrieve_bfs": {
            "context": ret_bfs.context,
            "items": [
                {
                    "id": i.id,
                    "kind": i.kind,
                    "score": round(i.score, 6),
                    "score_parts": i.score_parts.to_dict() if i.score_parts else None,
                    "tokens": i.tokens,
                }
                for i in ret_bfs.items
            ],
            "total_tokens": ret_bfs.total_tokens,
        },
        "retrieve_hist_edges": [i.id for i in ret_hist.items if i.kind == "graph"],
        "retrieve_ppr": {
            "items": [
                {
                    "id": i.id,
                    "kind": i.kind,
                    "score": round(i.score, 6),
                    "tokens": i.tokens,
                }
                for i in ret_ppr.items
            ],
            "total_tokens": ret_ppr.total_tokens,
        },
        "search": [{"id": h.id, "score": round(h.score, 6)} for h in hits],
        "shortest_path": {"found": path.found, "hops": path.hops, "nodes": path.nodes},
    }
    print(json.dumps(_normalize_for_json(payload), indent=2, sort_keys=True))


if __name__ == "__main__":
    main()
