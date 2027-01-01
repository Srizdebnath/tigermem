# Retrieval & Temporal Context

TigerMem retrieval combines deterministic lexical scoring, graph traversal, bitemporal filtering, optional reranking, and token-budgeted packing.

## Pipeline Overview

1. **Tokenize & Seed Selection (`seeds`):**
   - `bm25`: Okapi BM25 (`k1=1.5`, `b=0.75`) over ASCII alphanumeric lowercase tokens.
   - `synonyms`: Expands query tokens at query time using schema synonyms without mutating canonical IDs.
   - `embeddings`: Cosine similarity when an `Embedder` is provided (raises `embedder_required` otherwise).
   - `tigervector`: Server-side vector search via `GraphStore.vector_search()` on TigerVector-enabled TigerGraph graphs (async `retrieve` only; requires an `Embedder` and raises `tigervector_not_configured` when the index is not set up).
2. **Bitemporal Filtering:**
   - `as_of`: Filters facts by valid/event time (when the fact held in the world).
   - `known_at`: Filters facts by ingestion/assertion time (when the graph knew the fact).
   - Both accept ISO-8601 strings, `datetime` objects, or epoch seconds/milliseconds (UTC).
3. **Graph Traversal (`traversal`):**
   - `bfs`: Breadth-first expansion from seed nodes (default).
   - `dfs`: Depth-first expansion.
   - `ppr`: Personalized PageRank (`damping=0.85`, `iterations=20`). On TigerGraph, `gsql/queries/tm_ppr.gsql` provides MPP execution.
   - High-degree hub nodes above `skip_hubs` (default `50`) are skipped to avoid noisy fan-out.
4. **Reranking (`rerank`):**
   - `off`: Preserve seed/traversal ranking (default).
   - `lexical`: Jaccard/token overlap boost.
   - `embeddings`: Cosine similarity reranking when an `Embedder` is supplied.
5. **Token-Budgeted Packing:**
   - Uses deterministic token estimation (`max(1, (len(text) + 3) // 4)`) so Python and TypeScript produce identical packed context within `budget_tokens`.

## Citations & Answerability

- `tigermem.citations` (and `typescript/src/citations.ts`) verify that quoted evidence spans match their source text and attach provenance to retrieved facts.
- `check_answerable` and `check_citations` are exposed via MCP to help agents avoid unsupported claims.

## Graph Diff & Timeline

Use `diff` (Python `_diff.py`, TypeScript `diff.ts`, CLI `tigermem diff`, MCP `graph_diff`) to inspect added, updated, or invalidated nodes and edges between `since` and `until`, optionally filtered to a single `entity` or formatted as a chronological `timeline`.

## CLI Example

```bash
tigermem --store sqlite retrieve "Who works at Acme?" \
  --depth 2 \
  --max-nodes 50 \
  --budget-tokens 2000 \
  --as-of 2025-06-01T00:00:00Z \
  --explain
```
