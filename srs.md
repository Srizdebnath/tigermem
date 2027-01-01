# TigerMem — Software Requirements Specification (SRS)

**Version:** 0.1.0-draft  
**Status:** Draft (for review)  
**Reference Architecture:** [`hydra-db/selfgraph`](https://github.com/hydra-db/selfgraph) (cloned alongside at `../selfgraph`)  
**Target Graph Engine:** TigerGraph (Community Edition Docker 4.x & TigerGraph Savanna Cloud)

---

## 1. Purpose & Vision

**TigerMem** is an open-source, TigerGraph-native **temporal context and knowledge graph framework** for AI agents and applications. It provides the capabilities of HydraDB's **SelfGraph**—turning unstructured text, docs, and code into a versioned, source-backed context graph queried over SDK, CLI, and MCP—while built specifically for **TigerGraph's architecture**.

### Core Goals
1. **Context Graph, not just flat RAG:** Store entities, typed relations, preferences, decisions, source passages, evidence quotes, and bitemporal validity (`as_of` / `known_at`).
2. **Deterministic & Idempotent:** Content-addressed source versions, canonical deterministic IDs, and idempotent upserts across retries.
3. **Free & Deterministic by Default:** Capability ladders (`light` / `balanced` / `max` + `max_tier` ceiling) ensure the default `balanced` tier requires **no LLM and no embedding model**.
4. **TigerGraph-Verified Design:** Respect TigerGraph's real constraints (Schema Change Jobs, Dynamic Schema Change, RESTPP payloads/timeouts, token auth, no generic auto-increment surrogate keys, edge discrimination for versioned edges) while exploiting its strengths (native MPP parallel traversal, openCypher + GSQL, native TigerVector HNSW).
5. **Agent-First Ergonomics:** Structured error codes, actionable hints, citation checks, answerability checks, and full MCP tool exposure.

### Explicit Non-Goals (Core)
Following SelfGraph's core scope discipline:
- No bundled LLM or bundled embedding model in the core package.
- No arbitrary row-level tabular data ingestion (schema drafting reads table metadata only).
- No English-to-GSQL/Cypher generator in core.
- Core dependencies stay minimal (`pydantic` + TigerGraph connector extra); heavy extras (`llm`, `tokenizer`, `ner`, `mcp`, `code`, `otel`) are optional.

---

## 2. TigerGraph Architecture Verification

This section captures verified TigerGraph architectural properties and their direct impact on TigerMem's design.

| TigerGraph Capability / Constraint | Verified Behavior (TigerGraph 4.x) | Design Impact on TigerMem |
|---|---|---|
| **Deployment Targets** | **Community Edition (Docker)**: single-server container (`tigergraph/community:latest`), port `14240` (NGINX proxy), scale caps, no HA. **Savanna (Cloud)**: managed, separated storage/compute, port `443`, control-plane API `https://api.tgcloud.io`. | Support both via one connection config (`TIGERMEM_TG_HOST`, `TIGERMEM_TG_GRAPH`, `TIGERMEM_TG_TOKEN`, optional `TIGERMEM_TG_SECRET` / port / SSL). Never log or echo tokens/secrets. |
| **Authentication** | Token-based auth prioritized over raw user/password; `pyTigerGraph` supports `getToken()` and unified 4.x RESTPP endpoints. | Support explicit bearer token or secret-to-token exchange in the store; fail with coded `store_auth_failed`. |
| **Schema Evolution** | DDL runs as **Schema Change Jobs** managed by Dynamic Schema Change (DSC). Active loading jobs block/delay schema updates; frequent ad-hoc DDL causes contention. | **Critical:** Do **not** run `ALTER GRAPH` on every new entity/relation type discovered by an LLM. Use a **fixed generic TigerGraph schema** (`TMNode` vertex + `TMEdge` edge with JSON payload + indexed scalar keys), mirroring SelfGraph's Kùzu/SQLite approach, with an optional future typed-projection export. |
| **Vertex & Edge Identity** | Vertices have a typed `PRIMARY_ID` (string). Directed/undirected edges between two vertex types require a discriminator (`DISCRIMINATOR(...)`) to store multiple parallel edges (e.g., multiple revisions of the same relation). | Encode `ns` + record `id` in composite keys (e.g., `TMNode` primary id `"{ns}\x1f{id}"`, or separate `ns` attribute + hash key). For versioned edges, use `revision` (or `id#revision`) as the edge **discriminator** so every historical version of a relation coexists natively without overwriting. |
| **Transactions & Atomicity** | TigerGraph RESTPP `upsertData()` supports atomic batch requests (`atomic=True`), conflict resolution, and `ackAll`. It does **not** expose multi-request SQL-style interactive transactions (`BEGIN`/`COMMIT`/`ROLLBACK`) over HTTP. | Document `transaction()` in `TigerGraphStore` as a **buffered/atomic-batch context** for pure upserts (flushed on clean exit) or auto-commit fallback with explicit capability flag `AUTO_COMMIT = True` (matching HydraDB/Kùzu in SelfGraph). `lock_node()` is serialized client-side or best-effort no-op. |
| **Query Languages** | **GSQL** (Turing-complete, MPP parallel accumulators, pre-installed parameterized queries via RESTPP) and embedded **openCypher** (`MATCH`/`WHERE`/`RETURN`). | Implement `GraphPrimitives` using **RESTPP upsert/vertex/edge APIs** + a small set of **installed GSQL queries** (and/or openCypher where verified on the target version). Avoid string-interpolating user data into queries. |
| **RESTPP Limits** | Subject to request-body size limits and server/query timeouts (`REST-4000`). | Chunk batch writes (`upsert_nodes`, `create_edges`), paginate scans with `id_gt` / `limit` (default `1000`), and map timeouts to `TransientError` / `query_failed`. |
| **Native Vector Search (TigerVector)** | Decoupled embedding segments with HNSW indexes (Cosine, L2, IP), up to 4,096 dims in CE and 32,768 in Enterprise, usable via `vectorSearch()` in GSQL `ACCUM` blocks. | Keep **core retrieval vector-free** (matching SelfGraph). Offer an **optional TigerVector seeding adapter** (`seeds="tigervector"`) as a Phase 3 TigerGraph-native enhancement. |

---

## 3. Architecture Overview

### Core Invariant (Inherited from SelfGraph)
**The SDK owns all business logic.** Merge, bitemporal versioning, deterministic ID derivation, validation, contradiction handling, entity resolution, ontology matching, and retrieval ranking live in the SDK (`_ops.py` and resource classes).

The store (`TigerGraphStore`) implements **only** the `GraphStore` / `GraphPrimitives` interface—translating graph primitives into TigerGraph RESTPP/GSQL/openCypher calls without leaking dialect into `_ops.py`.

```text
┌─────────────────────────────────────────────────────────────────┐
│  Surfaces:  Python SDK  |  CLI (tigermem)  |  MCP Server        │
│             (optional TS SDK in later phase)                    │
└──────────────────────────────┬──────────────────────────────────┘
                               ▼
┌─────────────────────────────────────────────────────────────────┐
│  Runtime & Config (runtime.py, GraphSettings, TIGERMEM_*)       │
└──────────────────────────────┬──────────────────────────────────┘
                               ▼
┌─────────────────────────────────────────────────────────────────┐
│  Core SDK Logic (backend-agnostic)                              │
│  • ids.py        (deterministic canonical IDs, blake2b hashes)  │
│  • models.py     (pydantic v2 domain & I/O models)              │
│  • tiers.py      (light / balanced / max ladders & ceilings)    │
│  • schema.py     (optional TBox, aliases, synonyms, modes)      │
│  • _ops.py       (CRUD, versioning, merge, source diff)         │
│  • extraction/   (chunking, regex, spacy, llm/instructor)       │
│  • resolution.py (exact, default, fuzzy, llm + merge/unmerge)   │
│  • contradiction.py (off, warn, supersede, llm judge)           │
│  • retrieval.py  (BM25/synonym/embed seeds, BFS/DFS/PPR,        │
│                   rerank, budget_tokens, as_of/known_at)        │
│  • citations.py  (check_citations, check_answerable)            │
│  • code/         (tree-sitter 18 langs, impact, unused, SCIP)   │
│  • sync.py       (folder sync, globs, remove_missing)           │
│  • errors.py     (coded exceptions + agent-friendly hints)      │
└──────────────────────────────┬──────────────────────────────────┘
                               ▼
┌─────────────────────────────────────────────────────────────────┐
│  GraphStore Protocol (protocols.py)                             │
│  • TigerGraphStore (primary — RESTPP + GSQL/openCypher)         │
│  • In-memory / SQLite test store (fast unit tests without Docker)│
└─────────────────────────────────────────────────────────────────┘
```

---

## 4. Functional Requirements

### 4.1 Data Model & Deterministic IDs
All models are Pydantic v2. All IDs are deterministic, NFC-normalized, length-bounded (<= 1024 UTF-8 bytes), and reject control characters, lone surrogates, and `__proto__` keys.

- **Entity**: `id = "<slug(type)>:<canonical_name>"` (org suffix stripping for org types, symbol spelling for `C++`/`C#`/`.NET`, NFKC + casefold folding). Fields: `type`, `name`, `aliases`, `external_ids`, `properties`, `placeholder`.
- **Relation (bitemporal, versioned)**: `id = "relation:<blake2b_24(from_id, UPPER_SNAKE(type), to_id)>"`. Fields: `from_entity`, `type`, `to_entity`, `properties`, `evidence[]`, `event_time` (`valid_from`), `valid_to`, `known_at` / ingestion time, `revision`, `is_current`, `invalidated_by`, `certified` (`Certification`).
- **Preference (versioned)**: `id = "preference:<blake2b_24(subject, stance, folded_key, value)>"`. Fields: `subject_entity`, `stance`, `key`, `value_entity`, `strength` (0..1), `properties`, `evidence[]`, `revision`, `is_current`.
- **DecisionTrace**: `id = "decision:<blake2b_24(actor_or_none, title)>"`. Fields: `actor_entity`, `title`, `summary`, `rationale`, `status`, `outcome_entity`, `alternative_entities[]`, `steps[]` (ordered relation IDs), `evidence[]`, `event_time`.
- **Source & SourceVersion**: `source:<source_id>` and content-addressed `sv:<blake2b_24(source_id, text_digest(text, chunk_sizes))>`. Line endings normalized (`CRLF`/`CR` -> `LF`, strip leading BOM) so line-ending changes never mint new versions.
- **Chunk**: `<source_version>:chunk:<index>`.
- **EvidenceRecord**: Links claims (`target_id`) to `source_id`, `source_version`, `chunk_id`, `quote`, `start_offset`, `end_offset`, `confidence`.
- **MergeRecord**: Records entity merges (`survivor_id`, `absorbed_id`, `actor`, `note`, `rewrites[]`) to support full **unmerge**.
- **Namespace isolation**: Every read/write is scoped to `ns` (validated NFC, no invisible chars, <= 1024 bytes). Multiple isolated graphs/projects coexist in one TigerGraph graph via `ns`.

### 4.2 Capability Ladders & Cost Ceilings (`tiers.py`)
Every capability is a ladder from light/free to heavy/LLM-powered. Passing `llm=` enables LLM extraction **only**; no other capability auto-escalates. `max_tier` clamps requested tiers before checking dependencies.

| Capability | Ladder | `light` preset | `balanced` preset (default) | `max` preset | `balanced` ceiling |
|---|---|---|---|---|---|
| `extraction` | `off`, `regex`, `spacy`, `llm` | `regex` | `spacy` | `llm` | `spacy` |
| `resolution` | `exact`, `default`, `fuzzy`, `llm` | `exact` | `default` | `llm` | `fuzzy` |
| `contradiction` | `off`, `warn`, `supersede`, `llm` | `warn` | `warn` | `llm` | `supersede` |
| `seeds` | `bm25`, `synonyms`, `embeddings` | `bm25` | `synonyms` | `embeddings` | `synonyms` |
| `traversal` | `bfs`, `dfs`, `ppr` | `bfs` | `bfs` | `ppr` | `ppr` |
| `rerank` | `off`, `lexical`, `embeddings` | `off` | `off` | `embeddings` | `lexical` |

Results always report which tier actually executed (`tiers` field on `InsertResult`, `RetrievalResult`, and `graph.tiers`).

### 4.3 Ingestion & Extraction
- **`insert.text(text, source_id=..., event_time=..., chunking="tokens"|"markdown", force=False, replace_source=False, ...)`**:
  - Normalizes text and hashes to content-addressed `source_version_id`. Skips re-extraction when unchanged unless `force=True`.
  - Chunking: token-aware (`tiktoken` optional) or markdown heading-aware (preserving section metadata).
  - Extraction passes: `entities`, `relations`, `preferences`, `decisions` (via regex, spaCy NER, or LLM via `instructor`/`litellm` with customizable `instructions`/`prompts`).
  - `replace_source=True`: retires facts only stated by older versions of `source_id`, returning `source_diff` (`kept`, `added`, `retired`).
- **`insert.facts(...)`**: Direct structured insertion of entities, relations, preferences, decisions, and evidence (no extraction).
- **`placeholders=True`**: Optionally creates placeholder entities when facts reference missing IDs.
- **External ID conflict detection**: Fails with `external_id_conflict` if two mentions of one entity ID disagree on an external ID value.

### 4.4 Entity Resolution & Merge/Unmerge
- Tiers: `exact` -> `default` (canonicalization) -> `fuzzy` (similarity threshold + bounded `max_comparisons`) -> `llm` (`SameEntity` structured verdict on undecided candidates).
- Manual merge (`merge_entities(survivor_id, absorbed_id, actor, note)`) and `unmerge(merge_id)`.
- `entity_merges` lists merge history; `maintenance.duplicate_entities` scans for candidate duplicates.

### 4.5 Contradiction Handling & Temporal Versioning
- Single-value constraints via schema `max_count`.
- Modes: `off`, `warn` (default — keep both, emit `InsertWarning`), `supersede` (retire old version, keep readable via `as_of`), `llm` (judge makes **at most 1 LLM call per new relation that has a rival**, 0 for unchanged relations).
- Certified relations block automatic overwrite/retirement (`relation_certified`).
- Explicit mutations: `update_relation`, `correct_relation` (fix a revision in place or adjust `event_time`), `end_relation` (retire as of `at`), `certify_relation`.

### 4.6 Schema & Ontology
- Optional TBox schema defining entity types, relation types, allowed endpoints, property types, `max_count`, `aliases` (rewritten on write -> affects IDs), `synonyms` (query-time matching only -> never alters stored IDs), `definitions`, `mappings`, and `certified`.
- Validation modes: `off`, `warn`, `strict`.
- Schema versioning stored in namespace; rejects older schema writes with `schema_outdated`.
- `draft_schema_from_tables(tables)` (metadata only, no user rows).
- Import/export: Apache Ossie ontology import/export and Obsidian vault export.

### 4.7 Retrieval, Temporal Queries & Trust Checks
- **`retrieve(query, ...)`**:
  - Seeding: BM25 (built-in, no extra), schema synonyms, or caller-supplied `Embedder` vectors (optional Phase 3: TigerVector HNSW).
  - Traversal: `bfs`, `dfs`, or `ppr` (Personalized PageRank), with `depth`/`max_depth`, `max_nodes`, `skip_hubs` (>= 50 relations), `types`, `relation_types`, `source_ids`.
  - Bitemporal filters: `as_of` (valid time), `known_at` (system/ingestion time), `valid_from` / `valid_to` with `valid_mode="overlaps"|"starts"`.
  - Reranking: `off`, `lexical`, or `embeddings` + `diversity` (0..1) + recency decay (`half_life_days`).
  - Budget & formatting: `budget_tokens`, `max_passages`, `numbered`, `number_passages_only`, `include_subgraph`, `include_invalidated`, `explain`.
  - Prints source passages first (`SOURCE | ...`) followed by graph facts (`GRAPH | ...`).
- **`search(query, ...)`**: Ranked hit search across entities and/or passages.
- **`neighbors(entity_id, direction, limit, ...)`** & **shortest path (`from_id`, `to_id`)**.
- **`check_answerable(question, terms=..., depth=...)`**: Checks ontology/term coverage and graph connectivity before answering.
- **`check_citations(answer, ...)`**: Verifies `[n]` citations in a generated answer against retrieved evidence records.
- **`graph_diff(since, until, entity=..., timeline=..., limit=...)`**: Shows what changed in a time window.

### 4.8 Code Graphs & Folder Sync
- **`index_code` / `code_impact` / `code_unused` / `code_endpoints`**: Optional `code` extra using `tree-sitter` (18 languages matching SelfGraph's `pyproject.toml`), with optional SCIP index ingestion and `at_commit` git SHA queries.
- **`sync_folder`**: Incremental directory sync with `globs` (default `**/*.md`, `**/*.txt`), `remove_missing`, and `dry_run`.

### 4.9 Typed Resources & Maintenance
- `entities`: `get`, `list`, `find`, `create`, `update`, `retype`, `delete`, `evidence`, `merges`, `merge`, `unmerge`
- `relations`: `get`, `list`, `versions`, `evidence`, `create`, `update`, `correct`, `end`, `certify`, `delete`
- `preferences`: `get`, `list`, `versions`, `create`, `update`, `delete`
- `decisions`: `get`, `list`, `create`, `update`, `delete`
- `sources`: `list`, `versions`, `forget` (`mode="retire"|"erase"`, `dry_run`)
- `maintenance`: `decay`, `prune` (`older_than`, `min_relevance`, `orphaned`, `max_delete`, `dry_run`), `duplicate_entities`, `dedupe`, `rename_type`, `migrate_attributes` (`rename`/`drop`/`default`), `doctor`
- `run_query` / `run_cypher`: Read-only escape hatch guarded against mutations, with `timeout` and `max_rows` caps.

### 4.10 Surfaces: SDK, CLI, MCP
- **Python SDK**: `TigerMem` async client (plus optional `SyncTigerMem` wrapper), `TigerGraphStore`, typed resources.
- **CLI (`tigermem`)**: Mirrors SelfGraph CLI commands (`init`/`install`, `analyze`, `insert`, `retrieve`, `search`, `diff`, `entity`, `relation`, `maintenance`, `doctor`, `mcp`).
- **MCP Server (`tigermem[mcp]`)**: Exposes the SelfGraph MCP tool catalog (`retrieve`, `search`, `insert_text`, `insert_facts`, `check_answerable`, `check_citations`, `graph_diff`, `neighbors`, CRUD tools, `maintenance_*`, `sync_folder`, `index_code`, `code_impact`, `code_unused`, `code_endpoints`, `run_cypher` read-only), returning structured `ToolError` (`error`, `error_type`, `code`, `field`, `hint`, `retryable`, `tool`) and typed output schemas.

---

## 5. TigerGraph Store Design (`TigerGraphStore`)

### 5.1 Required `GraphPrimitives` & `GraphStore` Contract
Must implement every method defined in `selfgraph/protocols.py`:
- **Lifecycle:** `initialize()`, `transaction()`, `close()` (after close, every call raises `StoreError(code="store_closed")`; second `close()` is a no-op).
- **Nodes:** `get_node`, `node_exists`, `lock_node`, `upsert_node`, `upsert_nodes`, `remove_node_label`, `match_nodes`, `count_nodes_in_ns`, `count_nodes_by_ns`, `delete_node`, `delete_nodes`, `delete_nodes_by`.
- **Edges:** `create_edge`, `create_edges`, `get_current_edge`, `list_edge_versions`, `update_current_edge`, `delete_edges`, `match_edges`, `count_edges_by_ns`, `child_nodes`, `delete_edges_touching_by_type`.
- **Counters & Raw Query:** `count_edge_versions_in_ns`, `run_cypher` (delegated to TigerGraph's embedded openCypher endpoint with read-only guard, timeout, and row cap).

### 5.2 Proposed Fixed TigerGraph Schema (GSQL)
To avoid Dynamic Schema Change overhead on dynamic entity/relation types:

```gsql
CREATE VERTEX TMNode (
  PRIMARY_ID pk STRING,       // "<ns>\x1f<label>\x1f<id>"
  ns STRING,
  label STRING,
  extra_label STRING,
  node_id STRING,
  doc STRING                  // Full JSON document of properties
) WITH primary_id_as_attribute="true"

CREATE DIRECTED EDGE TMEdge (
  FROM TMNode, TO TMNode,
  DISCRIMINATOR (edge_key STRING),  // "<edge_id>#<revision>"
  ns STRING,
  edge_type STRING,
  edge_id STRING,
  revision INT,
  is_current BOOL,
  from_label STRING,
  to_label STRING,
  doc STRING                  // Full JSON document of properties
)
```

*(Optionally, a Phase 3 command `tigermem export-typed-schema` can project the current ontology into native typed TigerGraph vertices/edges for BI/GraphStudio exploration, while keeping `TMNode`/`TMEdge` as the source of truth.)*

### 5.3 Installed GSQL Helper Queries
Installed once during `initialize()` (only when missing / version bumped) for high-throughput primitive execution:
1. `tm_match_nodes(ns, label, id_gt, skip_n, limit_n)`
2. `tm_match_edges(ns, from_label, to_label, edge_type, from_id, to_id, current_only, id_gt, skip_n, limit_n)`
3. `tm_get_edge_versions(ns, edge_id)`
4. `tm_count_nodes(label)` & `tm_count_edge_versions(ns)`
5. `tm_delete_nodes_batch(pks)` & `tm_delete_edges_by_id(ns, edge_id, revisions)`
6. *(Phase 3)* `tm_ppr(...)` and `tm_impact(...)` executing directly on TigerGraph's MPP engine.

---

## 6. Non-Functional Requirements

1. **Error Model:** Every failure raises a coded exception (`ValidationError`, `NotFoundError`, `ConflictError`, `ExtractionError`, `StoreError`, `TransientError`, etc.) with `code`, optional `field`, `hint`, and `retryable`—matching SelfGraph's `ErrorCode` and `HINTS` vocabulary.
2. **Security:**
   - Never include passwords, bearer tokens, secrets, or credentialed URIs in errors, hints, logs, or chained exceptions.
   - Read-only guard on `run_cypher` MCP tool (`read_only_query`).
   - File sync & code indexing restricted to configured workspace directory.
3. **Reliability & Idempotency:** Re-inserting identical text/facts produces zero duplicate entities or duplicate edge revisions.
4. **Testing Strategy:**
   - Fast unit tests using an in-memory/SQLite test store (no Docker required).
   - Shared `store_contract` test suite run against both the test store and a real **TigerGraph Community Edition Docker** instance.
   - LLM/Embedder tiers tested exclusively with deterministic fake clients (never real paid API calls in CI).
   - Drive async tests with `asyncio.run(...)` (no `pytest-asyncio` dependency, matching SelfGraph).
5. **Commit Discipline:** Every meaningful change in this repo is committed and pushed to GitHub with short, clear, one-line commit messages.

---

## 7. Phased Roadmap

### Phase 1 — Foundation & TigerGraph Store MVP
- Project scaffold (`pyproject.toml`, `src/tigermem/`, `tests/`, `.gitignore`, `README.md`).
- Core `errors.py`, `ids.py`, `models.py`, `tiers.py`, `protocols.py`.
- `TigerGraphStore` implementing `GraphStore` / `GraphPrimitives` against `TMNode`/`TMEdge` + `SQLiteStore` for fast local/unit testing.
- `store_contract` test suite passing on SQLite and verified against TigerGraph 4.x schema/RESTPP.

### Phase 2 — SelfGraph Core Parity
- `_ops.py`, typed resource classes (`entities`, `relations`, `preferences`, `decisions`, `sources`, `maintenance`).
- `schema.py` (TBox, validation modes, aliases/synonyms, versioning).
- `extraction/` (`chunking`, `regex`, `spacy`, `llm`), `resolution.py`, `contradiction.py`.
- `retrieval.py` (BM25/synonyms/embeddings seeds, BFS/DFS/PPR, bitemporal `as_of`/`known_at`, rerank, `budget_tokens`).
- `citations.py` (`check_answerable`, `check_citations`) and `_diff.py`.
- `runtime.py`, CLI (`tigermem`), and MCP server (`tigermem[mcp]`).

### Phase 3 — TigerGraph-Native Enhancements & Ecosystem
- Server-side GSQL MPP queries for PPR traversal and `code_impact`.
- Optional **TigerVector** HNSW hybrid seeding tier (`seeds="tigervector"`).
- `code/` indexer (tree-sitter, 18 languages) and `sync.py` folder watcher.
- Optional TypeScript SDK (`typescript/`) with byte-for-byte conformance tests.
- Optional typed-schema projection exporter for TigerGraph GraphStudio.

---

## 8. Open Questions (For Alignment)

1. **GitHub Remote Visibility:** Should the new GitHub repo `Srizdebnath/tigermem` be **public** or **private**?
2. **Primary SDK Scope:** Start with **Python only** (with TypeScript as Phase 3), or mirror both from day one?
3. **TigerGraph Instance:** Do you have a TigerGraph instance ready (local Docker Community Edition or Savanna Cloud) to run integration tests against, or should we build against the `store_contract` with SQLite first and add a `docker-compose.yml` for TigerGraph CE?
4. **TigerVector:** Do you want native **TigerVector HNSW** planned as an optional seeding tier (keeping core vector-free like SelfGraph), or strict no-vector-store always?
5. **Schema Strategy:** Confirm starting with the **fixed generic `TMNode`/`TMEdge` + JSON doc** schema (avoids DSC churn & handles arbitrary LLM-extracted types) with an optional typed-schema exporter later?
6. **Relation to `selfgraph`:** Should we copy/adapt core backend-agnostic modules directly from `../selfgraph` (preserving Apache-2.0 attribution) so we reach parity fast, or write from scratch following the same API contract?
