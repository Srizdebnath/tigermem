# TigerMem — Master Build Checklist (`todo.md`)

A complete, end-to-end checklist of **120+ tasks and subtasks** for building **TigerMem** from scratch in **Python + TypeScript** on **TigerGraph Savanna Cloud**.

Progress legend: `[ ]` todo · `[-]` in progress · `[x]` done

---

## Phase 0 — Repository, Tooling & CI Foundation (Tasks 1–12)

- [x] **001.** Initialize local git repository on `main` and author `srs.md`
  - [x] 001.1 Verify TigerGraph 4.x / Savanna Cloud architecture constraints
  - [x] 001.2 Lock schema strategy (`TMNode`/`TMEdge` generic graph + optional typed exporter)
  - [x] 001.3 Create public GitHub repo `Srizdebnath/tigermem` and push baseline
- [x] **002.** Create root repository scaffolding
  - [x] 002.1 Add `LICENSE` (Apache-2.0)
  - [x] 002.2 Add `.gitignore` covering Python, Node, caches, `.env`, local SQLite files
  - [x] 002.3 Add `README.md` with vision, quickstart, architecture diagram, and Savanna setup
  - [x] 002.4 Add `Makefile` with `dev`, `test`, `test-py`, `test-ts`, `conformance`, `lint`, `build`
  - [x] 002.5 Add `CHANGELOG.md` and `CONTRIBUTING.md`
- [-] **003.** Scaffold Python package (`pyproject.toml`, `src/tigermem/`)
  - [ ] 003.1 Configure `hatchling` build backend, Python `>=3.10`, dynamic version
  - [x] 003.2 Keep core deps minimal (`pydantic>=2.11`, `httpx>=0.27`)
  - [x] 003.3 Define optional extras: `tigergraph`, `llm`, `tokenizer`, `ner`, `mcp`, `code`, `otel`, `dev`, `all`
  - [ ] 003.4 Configure `ruff` (line-length 120, complexity cap 25) and `pyright` (basic mode)
  - [x] 003.5 Register console script entrypoint `tigermem = "tigermem.cli:main"`
- [-] **004.** Scaffold TypeScript package (`typescript/`)
  - [x] 004.1 Create `typescript/package.json` (`@tigermem/sdk`, Node `>=20`, ESM)
  - [x] 004.2 Create `tsconfig.json` (strict mode, declaration emit)
  - [x] 004.3 Configure `biome.json` (lint + format rules mirroring Python style)
  - [ ] 004.4 Configure `vitest` test runner and `tsup`/`tsc` build script
  - [x] 004.5 Keep runtime core deps minimal (`zod` or zero-dep validators + native `fetch`)
- [x] **005.** Set up GitHub Actions CI (`.github/workflows/ci.yml`)
  - [x] 005.1 Python lint (`ruff check`, `ruff format --check`, `pyright`)
  - [x] 005.2 Python unit tests on Python 3.10 & 3.12 (SQLite store)
  - [x] 005.3 TypeScript lint, typecheck, build, and tests on Node 20 & 22
  - [x] 005.4 Cross-SDK conformance test job (Python vs TypeScript byte-for-byte)
  - [x] 005.5 Optional Savanna Cloud integration test job (gated on repo secrets)
- [-] **006.** Configure environment & Savanna connection template
  - [x] 006.1 Create `.env.example` with `TIGERMEM_TG_HOST`, `TIGERMEM_TG_GRAPH`, `TIGERMEM_TG_TOKEN`, `TIGERMEM_TG_SECRET`, `TIGERMEM_TG_PORT`
  - [ ] 006.2 Ensure secret redaction helper prevents credentials in logs/errors/tracebacks

---

## Phase 1 — Core Contracts, Errors, IDs & Models (Py + TS) (Tasks 13–28)

- [ ] **007.** Implement coded error hierarchy in Python (`src/tigermem/errors.py`)
  - [ ] 007.1 Define `ErrorCode` literal union (validation, schema, reference, certified, extraction, store, auth, transient)
  - [ ] 007.2 Define `HINTS` mapping (actionable, agent-readable remediation text)
  - [ ] 007.3 Define `WarningCode` and `WARNING_HINTS` for non-fatal insert warnings
  - [ ] 007.4 Implement base `TigerMemError` with `code`, `field`, `hint`, `retryable`
  - [ ] 007.5 Implement subclasses: `ValidationError`, `NotFoundError`, `ConflictError`, `ExtractionError`, `StoreError`, `TransientError`, `SetupError`, `InternalError`
  - [ ] 007.6 Export `STORE_CLOSED_MESSAGE` constant and credential-redacting formatter
- [ ] **008.** Mirror coded error hierarchy in TypeScript (`typescript/src/errors.ts`)
  - [ ] 008.1 Match every `ErrorCode`, `HINTS`, `WarningCode`, `WARNING_HINTS` word-for-word with Python
  - [ ] 008.2 Implement matching error classes and `STORE_CLOSED_MESSAGE`
  - [ ] 008.3 Add parity test verifying Python & TypeScript error codes/hints match 100%
- [ ] **009.** Implement deterministic canonical IDs in Python (`src/tigermem/ids.py`)
  - [ ] 009.1 Unicode NFC/NFKC normalization, invisible-char stripping, casefolding
  - [ ] 009.2 JSON hygiene guards (`__proto__` rejection, depth cap 64, safe integer bounds, no NaN/Inf/lone surrogates)
  - [ ] 009.3 `slug()`, `clean_name()`, `normalize_source_text()` (CRLF/BOM normalization)
  - [ ] 009.4 `entity_id(type, name)` with org-suffix stripping & symbol spelling (`C++`, `C#`, `.NET`)
  - [ ] 009.5 `canonical_entity_id()`, `normalize_rel_type()` (`UPPER_SNAKE`)
  - [ ] 009.6 Length-prefixed `blake2b(digest_size=12)` hash helper for `relation_id`, `preference_id`, `decision_id`
  - [ ] 009.7 `source_node_id`, `source_version_id`, `text_version_id`, `chunk_id`, `evidence_id`, `profile_id`
  - [ ] 009.8 Namespace validation (`_require_namespace`, max 1024 UTF-8 bytes, NFC)
- [ ] **010.** Mirror deterministic canonical IDs in TypeScript (`typescript/src/ids.ts`)
  - [ ] 010.1 Implement matching `blake2b-96` hashing (Node `crypto` / pure fallback)
  - [ ] 010.2 Mirror every normalization, symbol-spelling, org-suffix, and ID rule exactly
  - [ ] 010.3 Add cross-SDK conformance fixtures testing 100+ tricky Unicode/symbol/org edge cases
- [ ] **011.** Implement capability ladders & cost ceilings (`tiers.py` / `tiers.ts`)
  - [ ] 011.1 Define `LEVELS`: `light`, `balanced`, `max`
  - [ ] 011.2 Define `LADDERS` for `extraction`, `resolution`, `contradiction`, `seeds`, `traversal`, `rerank`
  - [ ] 011.3 Define `PRESETS` and `CEILINGS` (ensuring `balanced` default stays free & deterministic)
  - [ ] 011.4 Implement `require_level`, `require_tier`, and `clamp` (clamp before dependency check)
- [ ] **012.** Implement domain & I/O models in Python (`src/tigermem/models.py`)
  - [ ] 012.1 Core records: `Entity`, `Relation`, `Preference`, `DecisionTrace`, `Evidence`, `EvidenceRecord`, `Certification`, `Correction`, `StatusChange`
  - [ ] 012.2 Versioning & diff records: `SourceInfo`, `SourceVersion`, `SourceDiff`, `GraphDiff`, `MergeRecord`, `MergeRewrite`, `Tombstone`
  - [ ] 012.3 Input DTOs: `EntityInput`, `RelationInput`, `PreferenceInput`, `DecisionTraceInput`, `EvidenceInput`, `Extraction`
  - [ ] 012.4 Result models: `InsertResult`, `InsertWarning`, `Page[T]`, `DeleteResult`, `RetrievalResult`, `RetrievalSeed`, `ScoreParts`, `ContextRecord`, `SearchResult`, `Neighbor`, `PathResult`
  - [ ] 012.5 Trust & maintenance models: `AnswerabilityReport`, `CitationReport`, `DecayResult`, `PruneResult`, `DedupeResult`, `RetypeResult`, `RenameTypeResult`, `MigrateAttributesResult`
- [ ] **013.** Mirror domain & I/O models in TypeScript (`typescript/src/models.ts`)
  - [ ] 013.1 Match JSON wire keys and null/omission rules identically with Python
  - [ ] 013.2 Implement input validation and helpful unknown-key `did you mean` suggestions
- [ ] **014.** Define protocols (`protocols.py` / `protocols.ts`)
  - [ ] 014.1 `GraphPrimitives` (all 24 node/edge/count/query methods)
  - [ ] 014.2 `GraphStore` (`initialize`, `transaction`, `close`)
  - [ ] 014.3 `LLMClient`, `Extractor`, `Embedder`, `Reranker`, `Provider`
  - [ ] 014.4 Export `STORE_METHODS` tuple and parity test checking both SDKs require identical methods

---

## Phase 2 — Storage Layer: SQLite Test Store + TigerGraph Savanna Store (Tasks 15–26)

- [ ] **015.** Build shared document-row helpers (`_docrows.py` / `docRows.ts`)
  - [ ] 015.1 JSON doc encode/decode with corruption detection -> `StoreError("invalid_stored_data")`
  - [ ] 015.2 Edge row hydration (`props`, `from_id`, `to_id`, `type`)
  - [ ] 015.3 Helper to merge partial updates onto current edge doc
- [ ] **016.** Build `SQLiteStore` for offline unit tests (Python & TypeScript)
  - [ ] 016.1 Schema tables: `tm_nodes`, `tm_edges` with indexes on `(ns, label, id)`, `(ns, edge_id, is_current)`
  - [ ] 016.2 Implement every `GraphPrimitives` and `GraphStore` method
  - [ ] 016.3 Enforce `store_closed` after `close()` and idempotent second `close()`
- [ ] **017.** Design & commit TigerGraph Savanna GSQL artifacts (`gsql/`)
  - [ ] 017.1 `schema.gsql`: fixed generic `TMNode` vertex + `TMEdge` directed edge with `DISCRIMINATOR (edge_key STRING)`
  - [ ] 017.2 `queries/tm_nodes.gsql`: `tm_match_nodes`, `tm_count_nodes`, `tm_delete_nodes_batch`
  - [ ] 017.3 `queries/tm_edges.gsql`: `tm_match_edges`, `tm_get_edge_versions`, `tm_count_edge_versions`, `tm_delete_edges_by_id`, `tm_delete_edges_touching`
  - [ ] 017.4 `queries/tm_schema_version.gsql`: metadata check for idempotent query installation
- [ ] **018.** Build Savanna Cloud HTTP transport & auth client (Python `stores/_tg_http.py`)
  - [ ] 018.1 Unified 4.x RESTPP base URL handling (HTTPS port 443, SSL verify on by default)
  - [ ] 018.2 Token auth (`Authorization: Bearer ...`) and secret-to-token exchange with auto-refresh
  - [ ] 018.3 Error mapper: HTTP 401/403 -> `store_auth_failed`, 404 graph -> `database_not_found`, `REST-4000`/timeout -> `TransientError`, paused Savanna workgroup -> `store_not_started`
  - [ ] 018.4 Retry with exponential backoff + jitter for transient network/503 responses
  - [ ] 018.5 Strict credential redaction across all request/response error messages
- [ ] **019.** Implement `TigerGraphStore` in Python (`src/tigermem/stores/tigergraph.py`)
  - [ ] 019.1 `initialize()`: verify graph connectivity, create `TMNode`/`TMEdge` if absent, install GSQL queries if missing/outdated
  - [ ] 019.2 Composite primary key encoding `<ns>\x1f<label>\x1f<id>` and edge discriminator `<edge_id>#<revision>`
  - [ ] 019.3 Node primitives (`get_node`, `node_exists`, `lock_node`, `upsert_node`, `upsert_nodes` chunked, `remove_node_label`, `match_nodes` paginated, counts, deletes)
  - [ ] 019.4 Edge primitives (`create_edge`, `create_edges` chunked, `get_current_edge`, `list_edge_versions`, `update_current_edge`, `delete_edges`, `match_edges`, `count_edges_by_ns`, `child_nodes`, `delete_edges_touching_by_type`)
  - [ ] 019.5 `transaction()`: atomic RESTPP batch buffer flushed on clean exit (`AUTO_COMMIT = True` flag documented)
  - [ ] 019.6 `run_cypher()`: delegate to TigerGraph openCypher endpoint with read-only guard, timeout, and `max_rows` cap
  - [ ] 019.7 `close()`: close HTTP pool, reject subsequent calls with `StoreError(code="store_closed", message=STORE_CLOSED_MESSAGE)`
- [ ] **020.** Implement `TigerGraphStore` in TypeScript (`typescript/src/stores/tigergraph.ts`)
  - [ ] 020.1 Mirror HTTP/token/error-mapping client using native `fetch` (`stores/tgHttp.ts`)
  - [ ] 020.2 Implement every `GraphStore` / `GraphPrimitives` method with identical key/doc encoding
  - [ ] 020.3 Enforce identical `store_closed` behavior and error codes
- [ ] **021.** Build shared `store_contract` test suite (`testing.py` / `testing.ts`)
  - [ ] 021.1 Node CRUD, batch upsert, pagination (`id_gt`, `skip`, `limit`), exact & `any_of` filters
  - [ ] 021.2 Edge CRUD, multi-revision coexistence, `current_only`, `from_in`/`to_in`, partial delete
  - [ ] 021.3 Multi-namespace isolation (zero cross-`ns` leaks)
  - [ ] 021.4 `close()` contract & idempotent double close
  - [ ] 021.5 Run against `SQLiteStore` in CI and against live **Savanna Cloud** instance via `TIGERMEM_TEST_STORE=tigergraph`
- [ ] **022.** Add Savanna Cloud setup & diagnostics doc (`docs/savanna.md`)
  - [ ] 022.1 Step-by-step Savanna workgroup creation, graph creation, token generation
  - [ ] 022.2 Handling paused compute / cold-start latency
  - [ ] 022.3 Batch size & timeout tuning recommendations

---

## Phase 3 — Core Operations, Versioning, Schema & Typed Resources (Py + TS) (Tasks 23–36)

- [ ] **023.** Build backend-agnostic `_ops` engine (`_ops.py` / `ops.ts`)
  - [ ] 023.1 Idempotent entity upsert with alias merging and `external_id_conflict` detection
  - [ ] 023.2 Bitemporal relation write/update/correct/end/certify state machine
  - [ ] 023.3 Preference versioning & invalidation flow
  - [ ] 023.4 Decision trace creation, updates, and step reference validation
  - [ ] 023.5 Source / SourceVersion / Chunk / Evidence linking and `source_diff` computation
  - [ ] 023.6 Entity merge (rewrite incident edges, record `MergeRecord`) and `unmerge`
- [ ] **024.** Implement optional TBox `schema` & ontology engine (`schema.py` / `schema.ts`)
  - [ ] 024.1 Schema model: entity types, relation types, endpoint constraints, property specs, `max_count`
  - [ ] 024.2 `aliases` (rewrite on write -> affects IDs) vs `synonyms` (query-time matching only)
  - [ ] 024.3 `definitions`, `mappings`, `certified` metadata preservation
  - [ ] 024.4 Validation modes: `off`, `warn`, `strict` (emit `SchemaViolation` / `schema_violation`)
  - [ ] 024.5 Schema persistence & version check (`schema_outdated` protection)
  - [ ] 024.6 `from_tables` schema drafter (metadata only, never user rows)
  - [ ] 024.7 Ontology term matcher (`terms.py` / `terms.ts`)
- [ ] **025.** Build typed resource classes (Python `resources/` & TS `resources/`)
  - [ ] 025.1 `entities`: `get`, `list`, `find` (exact + fuzzy), `create`, `update`, `retype`, `delete`, `evidence`, `merges`, `merge`, `unmerge`
  - [ ] 025.2 `relations`: `get`, `list`, `versions`, `evidence`, `create`, `update`, `correct`, `end`, `certify`, `delete`
  - [ ] 025.3 `preferences`: `get`, `list`, `versions`, `create`, `update`, `delete`
  - [ ] 025.4 `decisions`: `get`, `list`, `create`, `update`, `delete`
  - [ ] 025.5 `sources`: `list`, `versions`, `forget` (`mode="retire"|"erase"`, `dry_run`)
  - [ ] 025.6 `maintenance`: `decay`, `prune`, `duplicate_entities`, `dedupe`, `rename_type`, `migrate_attributes`, `doctor`
- [ ] **026.** Build read-only Cypher guard (`_cypher_guard.py` / `cypherGuard.ts`)
  - [ ] 026.1 Reject mutating clauses (`CREATE`, `MERGE`, `DELETE`, `DETACH`, `SET`, `REMOVE`, `DROP`, `CALL` writes)
  - [ ] 026.2 Raise `ValidationError(code="read_only_query")` with clear hint
- [ ] **027.** Build `TigerMem` client entry point (`client.py` / `index.ts`)
  - [ ] 027.1 Async context manager (`async with TigerMem(...) as g:` / `await using` or `.close()`)
  - [ ] 027.2 Expose `insert`, `retrieve`, `search`, `neighbors`, `path`, `diff`, `check_answerable`, `check_citations`, `entities`, `relations`, `preferences`, `decisions`, `sources`, `maintenance`, `tiers`, `run_cypher`
  - [ ] 027.3 Optional `SyncTigerMem` wrapper for Python sync scripts

---

## Phase 4 — Ingestion, Extraction, Resolution & Contradiction (Py + TS) (Tasks 28–36)

- [ ] **028.** Build chunking module (`extraction/chunking.py` / `chunking.ts`)
  - [ ] 028.1 Fixed-size / overlap character & token-aware chunking (`tiktoken` optional)
  - [ ] 028.2 Markdown heading-aware chunking preserving section breadcrumb metadata
  - [ ] 028.3 Deterministic chunk offsets for exact quote verification
- [ ] **029.** Build free/deterministic extraction tiers
  - [ ] 029.1 `regex` extractor (entities, simple relations, dates/event times) — Py + TS
  - [ ] 029.2 `spacy` NER extractor (Python optional `ner` extra, graceful fallback)
  - [ ] 029.3 Content-hash skip check (avoid re-extracting unchanged text unless `force=True`)
- [ ] **030.** Build LLM extraction tier (`extraction/llm` + `llm/` provider wrapper)
  - [ ] 030.1 Structured-output passes: `entities`, `relations`, `preferences`, `decisions`
  - [ ] 030.2 Customizable `instructions` and prompt templates (`PromptTemplate`)
  - [ ] 030.3 Map provider errors to `llm_rate_limited`, `llm_auth_failed`, `llm_model_not_found`, `invalid_llm_output`
  - [ ] 030.4 Mirror unit tests using deterministic fake `LLMClient` (never call real LLMs in CI)
- [ ] **031.** Build `insert` namespace (`insert.py` / `insert.ts`)
  - [ ] 031.1 `insert.text(...)` with `event_time`, `chunking`, `replace_source`, `placeholders`, `force`
  - [ ] 031.2 `insert.facts(...)` with direct structured entities/relations/preferences/decisions/evidence
  - [ ] 031.3 Report `tiers` executed, `warnings`, and `source_diff` on `InsertResult`
- [ ] **032.** Build entity resolution ladder (`resolution.py` / `resolution.ts`)
  - [ ] 032.1 `exact` & `default` canonical matching
  - [ ] 032.2 `fuzzy` similarity matching with `threshold` and `max_comparisons` bound
  - [ ] 032.3 `llm` `SameEntity` verdict only on undecided candidates (cost-bounded)
  - [ ] 032.4 Never overwrite conflicting `external_ids`
- [ ] **033.** Build contradiction handling ladder (`contradiction.py` / `contradiction.ts`)
  - [ ] 033.1 `off`, `warn`, `supersede` (auto-retire old version, keep readable via `as_of`)
  - [ ] 033.2 `llm` judge (bounded: at most 1 LLM call per new rival relation, 0 for unchanged)
  - [ ] 033.3 Respect `certified` lock (`relation_certified`)

---

## Phase 5 — Retrieval, Temporal Queries, Diffs & Trust (Py + TS) (Tasks 34–42)

- [ ] **034.** Build seeding layer (`retrieval.py` / `retrieval.ts`)
  - [ ] 034.1 Built-in BM25 lexical seeding over stored entity names, aliases, and chunk text
  - [ ] 034.2 Schema synonym expansion seeding (never mutating stored IDs)
  - [ ] 034.3 Caller-supplied `Embedder` vector seeding with entity embedding cache
- [ ] **035.** Build graph traversal strategies
  - [ ] 035.1 `bfs` with `depth`, `max_nodes`, `skip_hubs` (>= 50 relations), `types`, `relation_types`
  - [ ] 035.2 `dfs` bounded traversal
  - [ ] 035.3 `ppr` (Personalized PageRank) in-memory fallback + hook for Savanna GSQL MPP override
  - [ ] 035.4 `neighbors()` and shortest `path(from_id, to_id)`
- [ ] **036.** Build bitemporal filtering & diffs
  - [ ] 036.1 `as_of` (valid time) and `known_at` (system/ingestion time) snapshots
  - [ ] 036.2 `valid_from` / `valid_to` with `valid_mode="overlaps"|"starts"`
  - [ ] 036.3 `graph_diff(since, until, entity, timeline, limit)`
- [ ] **037.** Build reranking, diversity, recency & budget packing
  - [ ] 037.1 `off`, `lexical`, and `embeddings` rerank tiers
  - [ ] 037.2 Diversity MMR-style penalty (`diversity` 0..1) and recency decay (`half_life_days`)
  - [ ] 037.3 Token-budget context formatter (`budget_tokens`, `max_passages`, `numbered`, `number_passages_only`)
  - [ ] 037.4 `explain=True` returning `ScoreParts` breakdown per seed/hit
- [ ] **038.** Build trust & safety checks (`citations.py` / `citations.ts`)
  - [ ] 038.1 `check_answerable(question, terms, depth)` checking ontology coverage + connectivity
  - [ ] 038.2 `check_citations(answer, ...)` verifying `[n]` markers against retrieved source evidence
- [ ] **039.** Build cross-SDK conformance harness (`typescript/test/conformance/`)
  - [ ] 039.1 `py_side.py` and `ts_side.ts` running identical deterministic scenarios
  - [ ] 039.2 Compare IDs, schema validation, `from_tables`, term matching, `check_answerable`, BM25/synonym seeding, `graph.tiers`, and retrieval context byte-for-byte

---

## Phase 6 — Runtime Config, CLI & MCP Server (Py + TS) (Tasks 40–48)

- [ ] **040.** Build shared runtime factory (`runtime.py` / `runtime.ts`)
  - [ ] 040.1 `GraphSettings` reading `TIGERMEM_*` env vars + CLI flag overrides
  - [ ] 040.2 Store registry supporting `tigergraph` (Savanna) and `sqlite`
  - [ ] 040.3 Surface parity test ensuring every setting flows to SDK, CLI, MCP, and docs
- [ ] **041.** Build CLI (`tigermem`) in Python (and TS CLI mirror)
  - [ ] 041.1 `tigermem doctor` (verify Savanna connectivity, auth, schema/query versions)
  - [ ] 041.2 `tigermem init` / `install <agent>` (claude, cursor, codex, vscode, gemini, windsurf)
  - [ ] 041.3 `tigermem insert`, `retrieve`, `search`, `diff`
  - [ ] 041.4 `tigermem entity`, `relation`, `preference`, `decision`, `source`, `maintenance`
  - [ ] 041.5 `tigermem mcp` (stdio transport)
- [ ] **042.** Build MCP Server (`mcp/spec.py` & `mcp/server.py`, `mcpSpec.ts` & `mcp.ts`)
  - [ ] 042.1 Define tool descriptions, option docs, and JSON output schemas
  - [ ] 042.2 Expose read tools: `retrieve`, `search`, `neighbors`, `graph_diff`, `check_answerable`, `check_citations`, `get_*`, `list_*`, `find_entities`, `run_cypher` (read-only)
  - [ ] 042.3 Expose write tools (`--tools write`): `insert_text`, `insert_facts`, CRUD mutations, `merge`/`unmerge`, `maintenance_*`
  - [ ] 042.4 Structured `ToolError` replies with `code`, `field`, `hint`, `retryable`, `tool` (hint sent once per session per code)

---

## Phase 7 — Code Graphs, Folder Sync & TigerGraph-Native Enhancements (Tasks 43–52)

- [ ] **043.** Build folder sync (`sync.py`)
  - [ ] 043.1 Incremental glob scanning (`**/*.md`, `**/*.txt`), content-hash diffing
  - [ ] 043.2 `remove_missing` retirement and `dry_run` preview
  - [ ] 043.3 Workspace path containment security check
- [ ] **044.** Build tree-sitter code graph indexer (`code/`, optional `code` extra)
  - [ ] 044.1 Support 18 languages (Python, TS/JS, Go, Rust, Java, C/C++/C#, etc.)
  - [ ] 044.2 Extract symbols, calls, imports, constructs, references, routes/endpoints, tests
  - [ ] 044.3 Implement `index_code`, `code_impact`, `code_unused`, `code_endpoints`, `at_commit`
  - [ ] 044.4 Optional SCIP index loader for higher-precision cross-file resolution
- [ ] **045.** Add TigerGraph Savanna MPP server-side GSQL accelerators
  - [ ] 045.1 `tm_ppr.gsql`: native parallel Personalized PageRank over `TMNode`/`TMEdge`
  - [ ] 045.2 `tm_impact.gsql`: multi-hop upstream/downstream code impact query
  - [ ] 045.3 Automatic fallback to SDK traversal if GSQL accelerator is not installed
- [ ] **046.** Add optional **TigerVector** HNSW seeding tier (`seeds="tigervector"`)
  - [ ] 046.1 Opt-in schema change job adding vector embedding attribute to `TMNode`
  - [ ] 046.2 Sync caller-supplied embeddings via RESTPP
  - [ ] 046.3 GSQL `vectorSearch()` hybrid seeding combined with graph traversal
- [ ] **047.** Add typed-schema projection exporter (`tigermem export-typed-schema`)
  - [ ] 047.1 Emit GSQL DDL projecting active TBox ontology into native typed vertices/edges
  - [ ] 047.2 Emit loading/sync job definition for TigerGraph GraphStudio / BI exploration

---

## Phase 8 — Docs, Hardening, Release & Packaging (Tasks 48–52)

- [ ] **048.** Write user & contributor documentation (`docs/`)
  - [ ] 048.1 `quickstart.md`, `savanna.md`, `schema.md`, `tiers.md`, `retrieval.md`, `mcp.md`, `cli.md`, `errors.md`
  - [ ] 048.2 End-to-end Python & TypeScript examples (`examples/`)
- [ ] **049.** Security & reliability hardening
  - [ ] 049.1 Audit all error paths for secret/token leaks
  - [ ] 049.2 Fuzz/property tests for IDs, JSON hygiene guards, and read-only Cypher guard
  - [ ] 049.3 Benchmark ingest throughput & query latency on Savanna Cloud
- [ ] **050.** Release automation (`.github/workflows/publish.yml`)
  - [ ] 050.1 Python `vX.Y.Z` tag -> PyPI publish
  - [ ] 050.2 TypeScript `ts-vX.Y.Z` tag -> npm publish
  - [ ] 050.3 Verify version-vs-tag check and changelog gate

---

**Total scope:** 50 grouped tasks · **125+ concrete subtasks** across 8 phases.
