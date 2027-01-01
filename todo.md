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
- [x] **003.** Scaffold Python package (`pyproject.toml`, `src/tigermem/`)
  - [x] 003.1 Configure `hatchling` build backend, Python `>=3.10`, dynamic version
  - [x] 003.2 Keep core deps minimal (`pydantic>=2.11`, `httpx>=0.27`)
  - [x] 003.3 Define optional extras: `tigergraph`, `llm`, `tokenizer`, `ner`, `mcp`, `code`, `otel`, `dev`, `all`
  - [x] 003.4 Configure `ruff` (line-length 120, complexity cap 25) and `pyright` (basic mode)
  - [x] 003.5 Register console script entrypoint `tigermem = "tigermem.cli:main"`
- [x] **004.** Scaffold TypeScript package (`typescript/`)
  - [x] 004.1 Create `typescript/package.json` (`@tigermem/sdk`, Node `>=20`, ESM)
  - [x] 004.2 Create `tsconfig.json` (strict mode, declaration emit)
  - [x] 004.3 Configure `biome.json` (lint + format rules mirroring Python style)
  - [x] 004.4 Configure `vitest` test runner and `tsup`/`tsc` build script *(implemented with `node --test --import tsx` + `tsc`)*
  - [x] 004.5 Keep runtime core deps minimal (`zod` or zero-dep validators + native `fetch`)
- [x] **005.** Set up GitHub Actions CI (`.github/workflows/ci.yml`)
  - [x] 005.1 Python lint (`ruff check`, `ruff format --check`, `pyright`)
  - [x] 005.2 Python unit tests on Python 3.10 & 3.12 (SQLite store)
  - [x] 005.3 TypeScript lint, typecheck, build, and tests on Node 20 & 22
  - [x] 005.4 Cross-SDK conformance test job (Python vs TypeScript byte-for-byte)
  - [x] 005.5 Optional Savanna Cloud integration test job (gated on repo secrets)
- [x] **006.** Configure environment & Savanna connection template
  - [x] 006.1 Create `.env.example` with `TIGERMEM_TG_HOST`, `TIGERMEM_TG_GRAPH`, `TIGERMEM_TG_TOKEN`, `TIGERMEM_TG_SECRET`, `TIGERMEM_TG_PORT`
  - [x] 006.2 Ensure secret redaction helper prevents credentials in logs/errors/tracebacks

---

## Phase 1 — Core Contracts, Errors, IDs & Models (Py + TS) (Tasks 13–28)

- [x] **007.** Implement coded error hierarchy in Python (`src/tigermem/errors.py`)
  - [x] 007.1 Define `ErrorCode` literal union (validation, schema, reference, certified, extraction, store, auth, transient)
  - [x] 007.2 Define `HINTS` mapping (actionable, agent-readable remediation text)
  - [x] 007.3 Define `WarningCode` and `WARNING_HINTS` for non-fatal insert warnings
  - [x] 007.4 Implement base `TigerMemError` with `code`, `field`, `hint`, `retryable`
  - [x] 007.5 Implement subclasses: `ValidationError`, `NotFoundError`, `ConflictError`, `ExtractionError`, `StoreError`, `TransientError`, `SetupError`, `InternalError`
  - [x] 007.6 Export `STORE_CLOSED_MESSAGE` constant and credential-redacting formatter
- [x] **008.** Mirror coded error hierarchy in TypeScript (`typescript/src/errors.ts`)
  - [x] 008.1 Match every `ErrorCode`, `HINTS`, `WarningCode`, `WARNING_HINTS` word-for-word with Python
  - [x] 008.2 Implement matching error classes and `STORE_CLOSED_MESSAGE`
  - [x] 008.3 Add parity test verifying Python & TypeScript error codes/hints match 100%
- [x] **009.** Implement deterministic canonical IDs in Python (`src/tigermem/ids.py`)
  - [x] 009.1 Unicode NFC/NFKC normalization, invisible-char stripping, casefolding
  - [x] 009.2 JSON hygiene guards (`__proto__` rejection, depth cap 64, safe integer bounds, no NaN/Inf/lone surrogates)
  - [x] 009.3 `slug()`, `clean_name()`, `normalize_source_text()` (CRLF/BOM normalization)
  - [x] 009.4 `entity_id(type, name)` with org-suffix stripping & symbol spelling (`C++`, `C#`, `.NET`)
  - [x] 009.5 `canonical_entity_id()`, `normalize_rel_type()` (`UPPER_SNAKE`)
  - [x] 009.6 Length-prefixed `blake2b(digest_size=12)` hash helper for `relation_id`, `preference_id`, `decision_id`
  - [x] 009.7 `source_node_id`, `source_version_id`, `text_version_id`, `chunk_id`, `evidence_id`, `profile_id`
  - [x] 009.8 Namespace validation (`_require_namespace`, max 1024 UTF-8 bytes, NFC)
- [x] **010.** Mirror deterministic canonical IDs in TypeScript (`typescript/src/ids.ts`)
  - [x] 010.1 Implement matching `blake2b-96` hashing (Node `crypto` / pure fallback)
  - [x] 010.2 Mirror every normalization, symbol-spelling, org-suffix, and ID rule exactly
  - [x] 010.3 Add cross-SDK conformance fixtures testing 100+ tricky Unicode/symbol/org edge cases
- [x] **011.** Implement capability ladders & cost ceilings (`tiers.py` / `tiers.ts`)
  - [x] 011.1 Define `LEVELS`: `light`, `balanced`, `max`
  - [x] 011.2 Define `LADDERS` for `extraction`, `resolution`, `contradiction`, `seeds`, `traversal`, `rerank`
  - [x] 011.3 Define `PRESETS` and `CEILINGS` (ensuring `balanced` default stays free & deterministic)
  - [x] 011.4 Implement `require_level`, `require_tier`, and `clamp` (clamp before dependency check)
- [x] **012.** Implement domain & I/O models in Python (`src/tigermem/models.py`)
  - [x] 012.1 Core records: `Entity`, `Relation`, `Preference`, `DecisionTrace`, `Evidence`, `EvidenceRecord`, `Certification`, `Correction`, `StatusChange`
  - [x] 012.2 Versioning & diff records: `SourceInfo`, `SourceVersion`, `SourceDiff`, `GraphDiff`, `MergeRecord`, `MergeRewrite`, `Tombstone`
  - [x] 012.3 Input DTOs: `EntityInput`, `RelationInput`, `PreferenceInput`, `DecisionTraceInput`, `EvidenceInput`, `Extraction`
  - [x] 012.4 Result models: `InsertResult`, `InsertWarning`, `Page[T]`, `DeleteResult`, `RetrievalResult`, `RetrievalSeed`, `ScoreParts`, `ContextRecord`, `SearchResult`, `Neighbor`, `PathResult`
  - [x] 012.5 Trust & maintenance models: `AnswerabilityReport`, `CitationReport`, `DecayResult`, `PruneResult`, `DedupeResult`, `RetypeResult`, `RenameTypeResult`, `MigrateAttributesResult`
- [x] **013.** Mirror domain & I/O models in TypeScript (`typescript/src/models.ts`)
  - [x] 013.1 Match JSON wire keys and null/omission rules identically with Python
  - [x] 013.2 Implement input validation and helpful unknown-key `did you mean` suggestions
- [x] **014.** Define protocols (`protocols.py` / `protocols.ts`)
  - [x] 014.1 `GraphPrimitives` (all 24 node/edge/count/query methods)
  - [x] 014.2 `GraphStore` (`initialize`, `transaction`, `close`)
  - [x] 014.3 `LLMClient`, `Extractor`, `Embedder`, `Reranker`, `Provider`
  - [x] 014.4 Export `STORE_METHODS` tuple and parity test checking both SDKs require identical methods

---

## Phase 2 — Storage Layer: SQLite Test Store + TigerGraph Savanna Store (Tasks 15–26)

- [x] **015.** Build shared document-row helpers (`_docrows.py` / `docRows.ts`)
  - [x] 015.1 JSON doc encode/decode with corruption detection -> `StoreError("invalid_stored_data")`
  - [x] 015.2 Edge row hydration (`props`, `from_id`, `to_id`, `type`)
  - [x] 015.3 Helper to merge partial updates onto current edge doc
- [x] **016.** Build `SQLiteStore` for offline unit tests (Python & TypeScript)
  - [x] 016.1 Schema tables: `tm_nodes`, `tm_edges` with indexes on `(ns, label, id)`, `(ns, edge_id, is_current)`
  - [x] 016.2 Implement every `GraphPrimitives` and `GraphStore` method
  - [x] 016.3 Enforce `store_closed` after `close()` and idempotent second `close()`
- [x] **017.** Design & commit TigerGraph Savanna GSQL artifacts (`gsql/`)
  - [x] 017.1 `schema.gsql`: fixed generic `TMNode` vertex + `TMEdge` directed edge with `DISCRIMINATOR (edge_key STRING)`
  - [x] 017.2 `queries/tm_nodes.gsql`: `tm_match_nodes`, `tm_count_nodes`, `tm_delete_nodes_batch`
  - [x] 017.3 `queries/tm_edges.gsql`: `tm_match_edges`, `tm_get_edge_versions`, `tm_count_edge_versions`, `tm_delete_edges_by_id`, `tm_delete_edges_touching`
  - [x] 017.4 `queries/tm_schema_version.gsql`: metadata check for idempotent query installation
- [x] **018.** Build Savanna Cloud HTTP transport & auth client (Python `stores/_tg_http.py`)
  - [x] 018.1 Unified 4.x RESTPP base URL handling (HTTPS port 443, SSL verify on by default)
  - [x] 018.2 Token auth (`Authorization: Bearer ...`) and secret-to-token exchange with auto-refresh
  - [x] 018.3 Error mapper: HTTP 401/403 -> `store_auth_failed`, 404 graph -> `database_not_found`, `REST-4000`/timeout -> `TransientError`, paused Savanna workgroup -> `store_not_started`
  - [x] 018.4 Retry with exponential backoff + jitter for transient network/503 responses
  - [x] 018.5 Strict credential redaction across all request/response error messages
- [x] **019.** Implement `TigerGraphStore` in Python (`src/tigermem/stores/tigergraph.py`)
  - [x] 019.1 `initialize()`: verify graph connectivity, create `TMNode`/`TMEdge` if absent, install GSQL queries if missing/outdated
  - [x] 019.2 Composite primary key encoding `<ns>\x1f<label>\x1f<id>` and edge discriminator `<edge_id>#<revision>`
  - [x] 019.3 Node primitives (`get_node`, `node_exists`, `lock_node`, `upsert_node`, `upsert_nodes` chunked, `remove_node_label`, `match_nodes` paginated, counts, deletes)
  - [x] 019.4 Edge primitives (`create_edge`, `create_edges` chunked, `get_current_edge`, `list_edge_versions`, `update_current_edge`, `delete_edges`, `match_edges`, `count_edges_by_ns`, `child_nodes`, `delete_edges_touching_by_type`)
  - [x] 019.5 `transaction()`: atomic RESTPP batch buffer flushed on clean exit (`AUTO_COMMIT = True` flag documented)
  - [x] 019.6 `run_cypher()`: delegate to TigerGraph openCypher endpoint with read-only guard, timeout, and `max_rows` cap
  - [x] 019.7 `close()`: close HTTP pool, reject subsequent calls with `StoreError(code="store_closed", message=STORE_CLOSED_MESSAGE)`
- [x] **020.** Implement `TigerGraphStore` in TypeScript (`typescript/src/stores/tigergraph.ts`)
  - [x] 020.1 Mirror HTTP/token/error-mapping client using native `fetch` (`stores/tgHttp.ts`)
  - [x] 020.2 Implement every `GraphStore` / `GraphPrimitives` method with identical key/doc encoding
  - [x] 020.3 Enforce identical `store_closed` behavior and error codes
- [x] **021.** Build shared `store_contract` test suite (`testing.py` / `testing.ts`)
  - [x] 021.1 Node CRUD, batch upsert, pagination (`id_gt`, `skip`, `limit`), exact & `any_of` filters
  - [x] 021.2 Edge CRUD, multi-revision coexistence, `current_only`, `from_in`/`to_in`, partial delete
  - [x] 021.3 Multi-namespace isolation (zero cross-`ns` leaks)
  - [x] 021.4 `close()` contract & idempotent double close
  - [x] 021.5 Run against `SQLiteStore` in CI and against live **Savanna Cloud** instance via `TIGERMEM_TEST_STORE=tigergraph` *(gated on `TIGERMEM_TG_HOST`; verified live on `tigermemtest` AP-SOUTH-1)*
- [x] **022.** Add Savanna Cloud setup & diagnostics doc (`docs/savanna.md`)
  - [x] 022.1 Step-by-step Savanna workgroup creation, graph creation, token generation
  - [x] 022.2 Handling paused compute / cold-start latency
  - [x] 022.3 Batch size & timeout tuning recommendations

---

## Phase 3 — Core Operations, Versioning, Schema & Typed Resources (Py + TS) (Tasks 23–36)

- [x] **023.** Build backend-agnostic `_ops` engine (`_ops.py` / `ops.ts`)
  - [x] 023.1 Idempotent entity upsert with alias merging and `external_id_conflict` detection
  - [x] 023.2 Bitemporal relation write/update/correct/end/certify state machine
  - [x] 023.3 Preference versioning & invalidation flow
  - [x] 023.4 Decision trace creation, updates, and step reference validation
  - [x] 023.5 Source / SourceVersion / Chunk / Evidence linking and `source_diff` computation
  - [x] 023.6 Entity merge (rewrite incident edges, record `MergeRecord`) and `unmerge`
- [x] **024.** Implement optional TBox `schema` & ontology engine (`schema.py` / `schema.ts`)
  - [x] 024.1 Schema model: entity types, relation types, endpoint constraints, property specs, `max_count`
  - [x] 024.2 `aliases` (rewrite on write -> affects IDs) vs `synonyms` (query-time matching only)
  - [x] 024.3 `definitions`, `mappings`, `certified` metadata preservation
  - [x] 024.4 Validation modes: `off`, `warn`, `strict` (emit `SchemaViolation` / `schema_violation`)
  - [x] 024.5 Schema persistence & version check (`schema_outdated` protection)
  - [x] 024.6 `from_tables` schema drafter (metadata only, never user rows)
  - [x] 024.7 Ontology term matcher (`terms.py` / `terms.ts`)
- [x] **025.** Build typed resource classes (Python `resources/` & TS `resources/`)
  - [x] 025.1 `entities`: `get`, `list`, `find` (exact + fuzzy), `create`, `update`, `retype`, `delete`, `evidence`, `merges`, `merge`, `unmerge`
  - [x] 025.2 `relations`: `get`, `list`, `versions`, `evidence`, `create`, `update`, `correct`, `end`, `certify`, `delete`
  - [x] 025.3 `preferences`: `get`, `list`, `versions`, `create`, `update`, `delete`
  - [x] 025.4 `decisions`: `get`, `list`, `create`, `update`, `delete`
  - [x] 025.5 `sources`: `list`, `versions`, `forget` (`mode="retire"|"erase"`, `dry_run`)
  - [x] 025.6 `maintenance`: `decay`, `prune`, `duplicate_entities`, `dedupe`, `rename_type`, `migrate_attributes`, `doctor`
- [x] **026.** Build read-only Cypher guard (`_cypher_guard.py` / `cypherGuard.ts`)
  - [x] 026.1 Reject mutating clauses (`CREATE`, `MERGE`, `DELETE`, `DETACH`, `SET`, `REMOVE`, `DROP`, `CALL` writes)
  - [x] 026.2 Raise `ValidationError(code="read_only_query")` with clear hint
- [x] **027.** Build `TigerMem` client entry point (`client.py` / `index.ts`)
  - [x] 027.1 Async context manager (`async with TigerMem(...) as g:` / `await using` or `.close()`)
  - [x] 027.2 Expose `insert`, `retrieve`, `search`, `neighbors`, `path`, `diff`, `check_answerable`, `check_citations`, `entities`, `relations`, `preferences`, `decisions`, `sources`, `maintenance`, `tiers`, `run_cypher`
  - [x] 027.3 Optional `SyncTigerMem` wrapper for Python sync scripts

---

## Phase 4 — Ingestion, Extraction, Resolution & Contradiction (Py + TS) (Tasks 28–36)

- [x] **028.** Build chunking module (`extraction/chunking.py` / `chunking.ts`)
  - [x] 028.1 Fixed-size / overlap character & token-aware chunking (`tiktoken` optional)
  - [x] 028.2 Markdown heading-aware chunking preserving section breadcrumb metadata
  - [x] 028.3 Deterministic chunk offsets for exact quote verification
- [x] **029.** Build free/deterministic extraction tiers
  - [x] 029.1 `regex` extractor (entities, simple relations, dates/event times) — Py + TS
  - [x] 029.2 `spacy` NER extractor (Python optional `ner` extra, graceful fallback)
  - [x] 029.3 Content-hash skip check (avoid re-extracting unchanged text unless `force=True`)
- [x] **030.** Build LLM extraction tier (`extraction/llm` + `llm/` provider wrapper)
  - [x] 030.1 Structured-output passes: `entities`, `relations`, `preferences`, `decisions`
  - [x] 030.2 Customizable `instructions` and prompt templates (`PromptTemplate`)
  - [x] 030.3 Map provider errors to `llm_rate_limited`, `llm_auth_failed`, `llm_model_not_found`, `invalid_llm_output`
  - [x] 030.4 Mirror unit tests using deterministic fake `LLMClient` (never call real LLMs in CI)
- [x] **031.** Build `insert` namespace (`insert.py` / `insert.ts`)
  - [x] 031.1 `insert.text(...)` with `event_time`, `chunking`, `replace_source`, `placeholders`, `force`
  - [x] 031.2 `insert.facts(...)` with direct structured entities/relations/preferences/decisions/evidence
  - [x] 031.3 Report `tiers` executed, `warnings`, and `source_diff` on `InsertResult`
- [x] **032.** Build entity resolution ladder (`resolution.py` / `resolution.ts`)
  - [x] 032.1 `exact` & `default` canonical matching
  - [x] 032.2 `fuzzy` similarity matching with `threshold` and `max_comparisons` bound
  - [x] 032.3 `llm` `SameEntity` verdict only on undecided candidates (cost-bounded)
  - [x] 032.4 Never overwrite conflicting `external_ids`
- [x] **033.** Build contradiction handling ladder (`contradiction.py` / `contradiction.ts`)
  - [x] 033.1 `off`, `warn`, `supersede` (auto-retire old version, keep readable via `as_of`)
  - [x] 033.2 `llm` judge (bounded: at most 1 LLM call per new rival relation, 0 for unchanged)
  - [x] 033.3 Respect `certified` lock (`relation_certified`)

---

## Phase 5 — Retrieval, Temporal Queries, Diffs & Trust (Py + TS) (Tasks 34–42)

- [x] **034.** Build seeding layer (`retrieval.py` / `retrieval.ts`)
  - [x] 034.1 Built-in BM25 lexical seeding over stored entity names, aliases, and chunk text
  - [x] 034.2 Schema synonym expansion seeding (never mutating stored IDs)
  - [x] 034.3 Caller-supplied `Embedder` vector seeding with entity embedding cache
- [x] **035.** Build graph traversal strategies
  - [x] 035.1 `bfs` with `depth`, `max_nodes`, `skip_hubs` (>= 50 relations), `types`, `relation_types`
  - [x] 035.2 `dfs` bounded traversal
  - [x] 035.3 `ppr` (Personalized PageRank) in-memory fallback + hook for Savanna GSQL MPP override
  - [x] 035.4 `neighbors()` and shortest `path(from_id, to_id)`
- [x] **036.** Build bitemporal filtering & diffs
  - [x] 036.1 `as_of` (valid time) and `known_at` (system/ingestion time) snapshots
  - [x] 036.2 `valid_from` / `valid_to` with `valid_mode="overlaps"|"starts"`
  - [x] 036.3 `graph_diff(since, until, entity, timeline, limit)`
- [x] **037.** Build reranking, diversity, recency & budget packing
  - [x] 037.1 `off`, `lexical`, and `embeddings` rerank tiers
  - [x] 037.2 Diversity MMR-style penalty (`diversity` 0..1) and recency decay (`half_life_days`)
  - [x] 037.3 Token-budget context formatter (`budget_tokens`, `max_passages`, `numbered`, `number_passages_only`)
  - [x] 037.4 `explain=True` returning `ScoreParts` breakdown per seed/hit
- [x] **038.** Build trust & safety checks (`citations.py` / `citations.ts`)
  - [x] 038.1 `check_answerable(question, terms, depth)` checking ontology coverage + connectivity
  - [x] 038.2 `check_citations(answer, ...)` verifying `[n]` markers against retrieved source evidence
- [x] **039.** Build cross-SDK conformance harness (`typescript/test/conformance/`)
  - [x] 039.1 `py_side.py` and `ts_side.ts` running identical deterministic scenarios
  - [x] 039.2 Compare IDs, schema validation, `from_tables`, term matching, `check_answerable`, BM25/synonym seeding, `graph.tiers`, and retrieval context byte-for-byte

---

## Phase 6 — Runtime Config, CLI & MCP Server (Py + TS) (Tasks 40–48)

- [x] **040.** Build shared runtime factory (`runtime.py` / `runtime.ts`)
  - [x] 040.1 `GraphSettings` reading `TIGERMEM_*` env vars + CLI flag overrides
  - [x] 040.2 Store registry supporting `tigergraph` (Savanna) and `sqlite`
  - [x] 040.3 Surface parity test ensuring every setting flows to SDK, CLI, MCP, and docs
- [x] **041.** Build CLI (`tigermem`) in Python (and TS CLI mirror)
  - [x] 041.1 `tigermem doctor` (verify Savanna connectivity, auth, schema/query versions)
  - [x] 041.2 `tigermem init` / `install <agent>` (claude, cursor, codex, vscode, gemini, windsurf)
  - [x] 041.3 `tigermem insert`, `retrieve`, `search`, `diff`
  - [x] 041.4 `tigermem entity`, `relation`, `preference`, `decision`, `source`, `maintenance`
  - [x] 041.5 `tigermem mcp` (stdio transport)
- [x] **042.** Build MCP Server (`mcp/spec.py` & `mcp/server.py`, `mcpSpec.ts` & `mcp.ts`)
  - [x] 042.1 Define tool descriptions, option docs, and JSON output schemas
  - [x] 042.2 Expose read tools: `retrieve`, `search`, `neighbors`, `graph_diff`, `check_answerable`, `check_citations`, `get_*`, `list_*`, `find_entities`, `run_cypher` (read-only)
  - [x] 042.3 Expose write tools (`--tools write`): `insert_text`, `insert_facts`, CRUD mutations, `merge`/`unmerge`, `maintenance_*`
  - [x] 042.4 Structured `ToolError` replies with `code`, `field`, `hint`, `retryable`, `tool` (hint sent once per session per code)

---

## Phase 7 — Code Graphs, Folder Sync & TigerGraph-Native Enhancements (Tasks 43–52)

- [x] **043.** Build folder sync (`sync.py`)
  - [x] 043.1 Incremental glob scanning (`**/*.md`, `**/*.txt`), content-hash diffing
  - [x] 043.2 `remove_missing` retirement and `dry_run` preview
  - [x] 043.3 Workspace path containment security check
- [x] **044.** Build tree-sitter code graph indexer (`code/`, optional `code` extra)
  - [x] 044.1 Support 18 languages (Python, TS/JS, Go, Rust, Java, C/C++/C#, etc.)
  - [x] 044.2 Extract symbols, calls, imports, constructs, references, routes/endpoints, tests
  - [x] 044.3 Implement `index_code`, `code_impact`, `code_unused`, `code_endpoints`, `at_commit`
  - [x] 044.4 Optional SCIP index loader for higher-precision cross-file resolution
- [x] **045.** Add TigerGraph Savanna MPP server-side GSQL accelerators
  - [x] 045.1 `tm_ppr.gsql`: native parallel Personalized PageRank over `TMNode`/`TMEdge`
  - [x] 045.2 `tm_impact.gsql`: multi-hop upstream/downstream code impact query
  - [x] 045.3 Automatic fallback to SDK traversal if GSQL accelerator is not installed
- [x] **046.** Add optional **TigerVector** HNSW seeding tier (`seeds="tigervector"`)
  - [x] 046.1 Opt-in schema change job adding vector embedding attribute to `TMNode`
  - [x] 046.2 Sync caller-supplied embeddings via RESTPP
  - [x] 046.3 GSQL `vectorSearch()` hybrid seeding combined with graph traversal
- [x] **047.** Add typed-schema projection exporter (`tigermem export-typed-schema`)
  - [x] 047.1 Emit GSQL DDL projecting active TBox ontology into native typed vertices/edges
  - [x] 047.2 Emit loading/sync job definition for TigerGraph GraphStudio / BI exploration

---

## Phase 8 — Docs, Hardening, Release & Packaging (Tasks 48–52)

- [x] **048.** Write user & contributor documentation (`docs/`)
  - [x] 048.1 `quickstart.md`, `savanna.md`, `schema.md`, `tiers.md`, `retrieval.md`, `mcp.md`, `cli.md`, `errors.md`
  - [x] 048.2 End-to-end Python & TypeScript examples (`examples/`)
- [x] **049.** Security & reliability hardening
  - [x] 049.1 Audit all error paths for secret/token leaks
  - [x] 049.2 Fuzz/property tests for IDs, JSON hygiene guards, and read-only Cypher guard
  - [x] 049.3 Benchmark ingest throughput & query latency on Savanna Cloud *(live TG-00 AP-SOUTH-1 verified: 20 nodes in 2547 ms / 7.9/s, 40 edges in 4491 ms / 8.9/s, 1-hop p50=6541 ms, 2-hop p50=19647 ms, contract round-trip 96.5 s)* *(`scripts/benchmark_savanna.py --sqlite` verified; live Savanna Cloud benchmark pending)*
- [x] **050.** Release automation (`.github/workflows/publish.yml`)
  - [x] 050.1 Python `vX.Y.Z` tag -> PyPI publish
  - [x] 050.2 TypeScript `ts-vX.Y.Z` tag -> npm publish
  - [x] 050.3 Verify version-vs-tag check and changelog gate

---

**Total scope:** 50 grouped tasks · **125+ concrete subtasks** across 8 phases.
