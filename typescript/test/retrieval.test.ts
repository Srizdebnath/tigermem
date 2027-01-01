import assert from "node:assert/strict";
import test from "node:test";
import { checkAnswerableFromData, checkCitations } from "../src/citations.js";
import { graphDiffFromData } from "../src/diff.js";
import {
  DEFAULT_SKIP_HUBS,
  bm25Scores,
  estimateTokens,
  neighborsFromData,
  retrieveFromData,
  searchFromData,
  shortestPathFromData,
  tokenize,
} from "../src/retrieval.js";
import type { GraphEdge, GraphNode } from "../src/retrieval.js";

function sampleGraph(): { nodes: GraphNode[]; edges: GraphEdge[] } {
  const nodes: GraphNode[] = [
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
  const edges: GraphEdge[] = [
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
  return { nodes, edges };
}

test("tokenize, estimateTokens, and bm25Scores", () => {
  assert.deepEqual(tokenize("Alice's Graph-DB v4.0!"), ["alice", "s", "graph", "db", "v4", "0"]);
  assert.equal(estimateTokens(""), 0);
  assert.equal(estimateTokens("abcd"), 1);
  assert.equal(estimateTokens("abcde"), 2);
  const scores = bm25Scores(
    ["alpha"],
    [tokenize("alpha beta"), tokenize("alpha alpha alpha"), tokenize("gamma")],
  );
  assert.ok(scores[1] > scores[0]);
  assert.equal(scores[2], 0);
});

test("retrieval synonym seeding, formatting, bitemporal filters, and budget", () => {
  const { nodes, edges } = sampleGraph();
  const synRes = retrieveFromData("developer", nodes, edges, {
    seeds: "synonyms",
    synonyms: { developer: ["engineering"] },
    numbered: true,
    numberPassagesOnly: true,
    explain: true,
  });
  assert.equal(synRes.items[0].kind, "source");
  assert.ok(synRes.context.includes("[1] SOURCE |"));
  assert.ok(synRes.items[0].score_parts);

  const hist = retrieveFromData("Alice", nodes, edges, {
    seeds: "bm25",
    depth: 1,
    asOf: "2025-02-01T00:00:00Z",
  });
  const histIds = new Set(
    hist.items.filter((i) => i.kind === "graph").map((i) => i.metadata.edge_id),
  );
  assert.ok(histIds.has("rel:alice_works_acme"));
  assert.ok(!histIds.has("rel:alice_works_beta"));

  const budgeted = retrieveFromData("Alice", nodes, edges, {
    seeds: "bm25",
    budgetTokens: 18,
    maxPassages: 1,
  });
  assert.ok(budgeted.total_tokens <= 18);
});

test("skip_hubs >= 50, search, neighbors, shortest path, citations, and diff", () => {
  assert.equal(DEFAULT_SKIP_HUBS, 50);
  const hubNodes: GraphNode[] = [{ id: "hub:0", type: "Hub", name: "Central Hub" }];
  const hubEdges: GraphEdge[] = [];
  for (let i = 0; i < 52; i++) {
    const nid = `leaf:${String(i).padStart(2, "0")}`;
    hubNodes.push({ id: nid, type: "Leaf", name: `Leaf ${i}` });
    hubEdges.push({
      id: `e:${i}`,
      from_entity: "hub:0",
      to_entity: nid,
      type: "LINKS",
      revision: 1,
    });
  }
  const hubRes = retrieveFromData("Central Hub", hubNodes, hubEdges, { seeds: "bm25", depth: 2 });
  assert.ok(hubRes.skipped_hubs.includes("hub:0"));
  assert.equal(hubRes.items.length, 0);

  const { nodes, edges } = sampleGraph();
  assert.equal(searchFromData("Alice", nodes, { kind: "entities" })[0].id, "person:alice");
  assert.deepEqual(
    neighborsFromData("person:alice", edges, { direction: "out" }).map((n) => n.entity_id),
    ["org:beta"],
  );
  const path = shortestPathFromData("person:alice", "person:bob", edges);
  assert.equal(path.found, true);
  assert.equal(path.hops, 2);

  const ans = checkAnswerableFromData("Alice Beta", nodes, edges, { terms: ["alice", "beta"] });
  assert.equal(ans.answerable, true);

  const cite = checkCitations(
    "Alice joined Beta Labs [1].",
    [{ quote: "Alice joined Beta Labs." }],
    {
      requireCitations: true,
      checkOverlap: true,
    },
  );
  assert.equal(cite.valid, true);

  const diff = graphDiffFromData(nodes, edges, "2025-05-01T00:00:00Z", "2025-07-01T00:00:00Z", {
    timeline: true,
  });
  assert.equal(diff.added_edges.length, 1);
  assert.equal(diff.retired_edges.length, 1);
  assert.ok(diff.timeline.length > 0);
});
