/**
 * TypeScript side of the Phase 5 byte-for-byte Py/TS conformance suite.
 */

import { checkAnswerableFromData, checkCitations } from "../../src/citations.js";
import { graphDiffFromData } from "../../src/diff.js";
import {
  neighborsFromData,
  retrieveFromData,
  round6,
  searchFromData,
  shortestPathFromData,
} from "../../src/retrieval.js";
import type { GraphEdge, GraphNode } from "../../src/retrieval.js";

const NODES: GraphNode[] = [
  { id: "person:alice", type: "Person", name: "Alice", created_at: "2025-01-01T00:00:00Z" },
  { id: "person:bob", type: "Person", name: "Bob", created_at: "2025-01-01T00:00:00Z" },
  { id: "org:acme", type: "Org", name: "Acme Corp", created_at: "2025-01-01T00:00:00Z" },
  { id: "org:beta", type: "Org", name: "Beta Labs", created_at: "2025-06-01T00:00:00Z" },
  {
    id: "sv:1:chunk:0",
    label: "Chunk",
    source_id: "doc-1",
    chunk_id: "sv:1:chunk:0",
    text: "Alice worked at Acme Corp in 2024.",
    event_time: "2025-01-10T00:00:00Z",
  },
  {
    id: "sv:2:chunk:0",
    label: "Chunk",
    source_id: "doc-2",
    chunk_id: "sv:2:chunk:0",
    text: "Alice joined Beta Labs in June 2025 for graph engineering.",
    event_time: "2025-06-10T00:00:00Z",
  },
];

const EDGES: GraphEdge[] = [
  {
    id: "rel:alice_works_acme",
    from_entity: "person:alice",
    to_entity: "org:acme",
    type: "WORKS_AT",
    revision: 1,
    is_current: false,
    valid_from: "2024-01-01T00:00:00Z",
    valid_to: "2025-06-01T00:00:00Z",
    known_at: "2025-01-10T00:00:00Z",
    source_id: "doc-1",
  },
  {
    id: "rel:alice_works_beta",
    from_entity: "person:alice",
    to_entity: "org:beta",
    type: "WORKS_AT",
    revision: 1,
    is_current: true,
    valid_from: "2025-06-01T00:00:00Z",
    valid_to: null,
    known_at: "2025-06-10T00:00:00Z",
    source_id: "doc-2",
  },
  {
    id: "rel:bob_works_beta",
    from_entity: "person:bob",
    to_entity: "org:beta",
    type: "WORKS_AT",
    revision: 1,
    is_current: true,
    valid_from: "2025-03-01T00:00:00Z",
    known_at: "2025-03-05T00:00:00Z",
    source_id: "doc-2",
  },
];

function sortKeys(value: unknown): unknown {
  if (typeof value === "number") return round6(value);
  if (Array.isArray(value)) return value.map(sortKeys);
  if (value && typeof value === "object") {
    const out: Record<string, unknown> = {};
    for (const key of Object.keys(value as Record<string, unknown>).sort()) {
      out[key] = sortKeys((value as Record<string, unknown>)[key]);
    }
    return out;
  }
  return value;
}

const retBfs = retrieveFromData("Alice", NODES, EDGES, {
  seeds: "bm25",
  traversal: "bfs",
  rerank: "lexical",
  depth: 2,
  numbered: true,
  numberPassagesOnly: true,
  explain: true,
});
const retPpr = retrieveFromData("developer", NODES, EDGES, {
  seeds: "synonyms",
  synonyms: { developer: ["engineering"] },
  traversal: "ppr",
  depth: 2,
  halfLifeDays: 30,
  referenceTime: "2025-06-15T00:00:00Z",
  explain: true,
});
const retHist = retrieveFromData("Alice", NODES, EDGES, {
  seeds: "bm25",
  depth: 1,
  asOf: "2025-02-01T00:00:00Z",
});
const hits = searchFromData("Alice", NODES, { kind: "entities" });
const nbrs = neighborsFromData("person:alice", EDGES, { direction: "out" });
const path = shortestPathFromData("person:alice", "person:bob", EDGES);
const ans = checkAnswerableFromData("Alice Beta", NODES, EDGES, { terms: ["alice", "beta"] });
const cite = checkCitations(
  "Alice joined Beta Labs [1].",
  [{ quote: "Alice joined Beta Labs in June 2025." }],
  { requireCitations: true, checkOverlap: true },
);
const diff = graphDiffFromData(NODES, EDGES, "2025-05-01T00:00:00Z", "2025-07-01T00:00:00Z", {
  timeline: true,
});

const payload = {
  answerable: ans,
  citations: cite,
  diff_summary: {
    added_edges: diff.added_edges.map((e) => e.id),
    added_nodes: diff.added_nodes.map((n) => n.id),
    modified_edges: diff.modified_edges.map((e) => e.id),
    modified_nodes: diff.modified_nodes.map((n) => n.id),
    retired_edges: diff.retired_edges.map((e) => e.id),
    timeline_ids: diff.timeline.map((ev) => ev.id),
  },
  neighbors: nbrs.map((n) => n.entity_id),
  retrieve_bfs: {
    context: retBfs.context,
    items: retBfs.items.map((i) => ({
      id: i.id,
      kind: i.kind,
      score: round6(i.score),
      score_parts: i.score_parts ?? null,
      tokens: i.tokens,
    })),
    total_tokens: retBfs.total_tokens,
  },
  retrieve_hist_edges: retHist.items.filter((i) => i.kind === "graph").map((i) => i.id),
  retrieve_ppr: {
    items: retPpr.items.map((i) => ({
      id: i.id,
      kind: i.kind,
      score: round6(i.score),
      tokens: i.tokens,
    })),
    total_tokens: retPpr.total_tokens,
  },
  search: hits.map((h) => ({ id: h.id, score: round6(h.score) })),
  shortest_path: { found: path.found, hops: path.hops, nodes: path.nodes },
};

console.log(JSON.stringify(sortKeys(payload), null, 2));
