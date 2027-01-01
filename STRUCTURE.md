# TigerMem — Canonical Repository Structure & Multi-Agent Contract

Every phase branch MUST follow this exact directory layout and file ownership map.
Do **not** invent parallel paths or modify files owned by another phase unless explicitly coordinated through the Orchestrator.

## Canonical Folder Tree

```text
tigermem/
├── .github/
│   └── workflows/
│       └── ci.yml                      # [Phase 0] Py lint/test + TS lint/test + conformance
├── .env.example                        # [Phase 0] Savanna Cloud env template (no real secrets)
├── .gitignore                          # [Phase 0] Python/Node/SQLite/cache ignores
├── CHANGELOG.md                        # [Phase 0] Keep a Changelog
├── CONTRIBUTING.md                     # [Phase 0] Contributor workflow
├── LICENSE                             # [Phase 0] Apache-2.0
├── Makefile                            # [Phase 0] dev/test/lint/conformance/build
├── README.md                           # [Phase 0] Project overview, quickstart, architecture
├── STRUCTURE.md                        # This canonical layout & ownership contract
├── srs.md                              # Approved Software Requirements Specification
├── todo.md                             # Master checklist (owned exclusively by Todo Tracker)
├── pyproject.toml                      # [Phase 0] hatchling, Py>=3.10, ruff, pyright, extras
│
├── gsql/                               # [Phase 2 & 7] TigerGraph Savanna GSQL artifacts
│   ├── schema.gsql                     # [Phase 2] Fixed generic TMNode + TMEdge schema
│   └── queries/
│       ├── tm_nodes.gsql               # [Phase 2] Node match/count/batch-delete queries
│       ├── tm_edges.gsql               # [Phase 2] Edge match/versions/count/delete queries
│       ├── tm_schema_version.gsql      # [Phase 2] Idempotent schema/query version marker
│       ├── tm_ppr.gsql                 # [Phase 7] MPP Personalized PageRank accelerator
│       ├── tm_impact.gsql              # [Phase 7] MPP code impact traversal accelerator
│       └── tm_vector_search.gsql       # [Phase 7] Optional TigerVector HNSW seeding query
│
├── src/
│   └── tigermem/
│       ├── __init__.py                 # [Phase 1] Public exports & __version__
│       ├── errors.py                   # [Phase 1] ErrorCode, HINTS, WarningCode, exceptions
│       ├── ids.py                      # [Phase 1] Canonical IDs, Unicode hygiene, blake2b-96
│       ├── models.py                   # [Phase 1] Pydantic v2 domain & I/O models
│       ├── protocols.py                # [Phase 1] GraphPrimitives, GraphStore, LLM/Embedder
│       ├── tiers.py                    # [Phase 1] LEVELS, LADDERS, PRESETS, CEILINGS, clamp
│       ├── testing.py                  # [Phase 2] Shared store_contract suite
│       ├── stores/
│       │   ├── __init__.py             # [Phase 2] Export TigerGraphStore, SQLiteStore
│       │   ├── _docrows.py             # [Phase 2] Shared JSON doc encode/decode helpers
│       │   ├── _tg_http.py             # [Phase 2] Savanna Cloud HTTPS/token/retry/error client
│       │   ├── sqlite.py               # [Phase 2] Real offline SQLiteStore (unit tests)
│       │   └── tigergraph.py           # [Phase 2] Real TigerGraphStore (Savanna RESTPP/GSQL/Cypher)
│       ├── _cypher_guard.py            # [Phase 3] Read-only Cypher validation guard
│       ├── _ops.py                     # [Phase 3] Backend-agnostic CRUD, versioning, merge, diff
│       ├── schema.py                   # [Phase 3] Optional TBox, validation modes, versioning
│       ├── terms.py                    # [Phase 3] Ontology term/synonym matching
│       ├── client.py                   # [Phase 3] Async TigerMem + SyncTigerMem client
│       ├── resources/
│       │   ├── __init__.py             # [Phase 3]
│       │   ├── common.py               # [Phase 3]
│       │   ├── entities.py             # [Phase 3]
│       │   ├── relations.py            # [Phase 3]
│       │   ├── preferences.py          # [Phase 3]
│       │   ├── decisions.py            # [Phase 3]
│       │   ├── sources.py              # [Phase 3]
│       │   └── maintenance.py          # [Phase 3]
│       ├── extraction/
│       │   ├── __init__.py             # [Phase 4]
│       │   ├── chunking.py             # [Phase 4] Token & markdown heading chunking
│       │   ├── regex_extractor.py      # [Phase 4] Free deterministic regex extractor
│       │   ├── spacy_extractor.py      # [Phase 4] Optional spaCy NER extractor
│       │   └── llm_extractor.py        # [Phase 4] Structured LLM extractor (instructor/litellm)
│       ├── insert.py                   # [Phase 4] insert.text / insert.facts namespace
│       ├── resolution.py               # [Phase 4] exact/default/fuzzy/llm entity resolution
│       ├── contradiction.py            # [Phase 4] off/warn/supersede/llm judge
│       ├── retrieval.py                # [Phase 5] BM25/synonym/embed seeds, BFS/DFS/PPR, bitemporal
│       ├── citations.py                # [Phase 5] check_answerable & check_citations
│       ├── _diff.py                    # [Phase 5] graph_diff window calculator
│       ├── runtime.py                  # [Phase 6] GraphSettings, TIGERMEM_*, store factory
│       ├── cli.py                      # [Phase 6] tigermem CLI
│       ├── mcp/
│       │   ├── __init__.py             # [Phase 6]
│       │   ├── spec.py                 # [Phase 6] Tool metadata, option docs, output schemas
│       │   └── server.py               # [Phase 6] MCP server + structured ToolError replies
│       ├── sync.py                     # [Phase 7] Incremental folder sync
│       ├── _export_tg_schema.py        # [Phase 7] Typed-schema GSQL projection exporter
│       └── code/
│           ├── __init__.py             # [Phase 7]
│           ├── languages.json          # [Phase 7] 18 language definitions
│           ├── parser.py               # [Phase 7] Real AST/tree-sitter + Python stdlib fallback
│           ├── graph.py                # [Phase 7] index_code, code_impact, code_unused, endpoints
│           └── scip.py                 # [Phase 7] Optional SCIP index loader
│
├── tests/                              # Real unit, integration & contract tests (no mocks as prod code)
│   ├── helpers.py                      # [Phase 2] Test store factory & unique_ns helpers
│   ├── test_errors.py                  # [Phase 1]
│   ├── test_ids.py                     # [Phase 1]
│   ├── test_models.py                  # [Phase 1]
│   ├── test_tiers.py                   # [Phase 1]
│   ├── test_protocols.py               # [Phase 1]
│   ├── test_store_contract.py          # [Phase 2] Runs on SQLite + live Savanna Cloud when configured
│   ├── test_tg_http.py                 # [Phase 2] HTTP/auth/error-mapping/redaction tests
│   ├── test_ops.py                     # [Phase 3]
│   ├── test_schema.py                  # [Phase 3]
│   ├── test_cypher_guard.py            # [Phase 3]
│   ├── test_resources.py               # [Phase 3]
│   ├── test_extraction.py              # [Phase 4]
│   ├── test_resolution.py              # [Phase 4]
│   ├── test_contradiction.py           # [Phase 4]
│   ├── test_retrieval.py               # [Phase 5]
│   ├── test_citations.py               # [Phase 5]
│   ├── test_diff.py                    # [Phase 5]
│   ├── test_runtime.py                 # [Phase 6]
│   ├── test_cli.py                     # [Phase 6]
│   ├── test_mcp.py                     # [Phase 6]
│   ├── test_sync.py                    # [Phase 7]
│   ├── test_code.py                    # [Phase 7]
│   └── test_export_tg_schema.py        # [Phase 7]
│
└── typescript/
    ├── package.json                    # [Phase 0] @tigermem/sdk, Node>=20, ESM
    ├── tsconfig.json                   # [Phase 0] strict TS config
    ├── biome.json                      # [Phase 0] Biome lint/format config
    ├── src/
    │   ├── index.ts                    # [Phase 1] Public exports
    │   ├── errors.ts                   # [Phase 1]
    │   ├── ids.ts                      # [Phase 1]
    │   ├── models.ts                   # [Phase 1]
    │   ├── protocols.ts                # [Phase 1]
    │   ├── tiers.ts                    # [Phase 1]
    │   ├── testing.ts                  # [Phase 2] Shared storeContract suite
    │   ├── stores/
    │   │   ├── docRows.ts              # [Phase 2]
    │   │   ├── tgHttp.ts               # [Phase 2]
    │   │   ├── sqlite.ts               # [Phase 2]
    │   │   └── tigergraph.ts           # [Phase 2]
    │   ├── cypherGuard.ts              # [Phase 3]
    │   ├── ops.ts                      # [Phase 3]
    │   ├── schema.ts                   # [Phase 3]
    │   ├── terms.ts                    # [Phase 3]
    │   ├── client.ts                   # [Phase 3]
    │   ├── resources/                  # [Phase 3] index/common/entities/relations/preferences/decisions/sources/maintenance
    │   ├── extraction/                 # [Phase 4] chunking/regexExtractor/llmExtractor
    │   ├── insert.ts                   # [Phase 4]
    │   ├── resolution.ts               # [Phase 4]
    │   ├── contradiction.ts            # [Phase 4]
    │   ├── retrieval.ts                # [Phase 5]
    │   ├── citations.ts                # [Phase 5]
    │   ├── diff.ts                     # [Phase 5]
    │   ├── runtime.ts                  # [Phase 6]
    │   ├── cli.ts                      # [Phase 6]
    │   ├── mcpSpec.ts                  # [Phase 6]
    │   ├── mcp.ts                      # [Phase 6]
    │   ├── sync.ts                     # [Phase 7]
    │   ├── exportTgSchema.ts           # [Phase 7]
    │   └── code/                       # [Phase 7] parser/graph/scip
    └── test/
        ├── errors.test.ts              # [Phase 1]
        ├── ids.test.ts                 # [Phase 1]
        ├── models.test.ts              # [Phase 1]
        ├── tiers.test.ts               # [Phase 1]
        ├── storeContract.test.ts       # [Phase 2]
        ├── ops.test.ts                 # [Phase 3]
        ├── schema.test.ts              # [Phase 3]
        ├── extraction.test.ts          # [Phase 4]
        ├── retrieval.test.ts           # [Phase 5]
        ├── conformance/                # [Phase 5] py_side.py + ts_side.ts byte-for-byte parity
        ├── runtime.test.ts             # [Phase 6]
        ├── mcp.test.ts                 # [Phase 6]
        └── code.test.ts                # [Phase 7]
```

## Branch & Worktree Map

| Phase | Branch | Worktree Path | Role |
|---|---|---|---|
| 0 | `phase-0-foundation` | `/home/ansh/tigermem/worktrees/phase-0` | Repo tooling, pyproject, TS setup, CI, docs scaffold |
| 1 | `phase-1-core-contracts` | `/home/ansh/tigermem/worktrees/phase-1` | Errors, IDs, models, tiers, protocols (Py + TS) |
| 2 | `phase-2-storage-layer` | `/home/ansh/tigermem/worktrees/phase-2` | GSQL schema/queries, SQLiteStore, TigerGraphStore, store_contract (Py + TS) |
| 3 | `phase-3-core-ops-schema` | `/home/ansh/tigermem/worktrees/phase-3` | ops, schema, terms, cypher guard, resources, client (Py + TS) |
| 4 | `phase-4-extraction-resolution` | `/home/ansh/tigermem/worktrees/phase-4` | Chunking, extractors, insert, resolution, contradiction (Py + TS) |
| 5 | `phase-5-retrieval-trust` | `/home/ansh/tigermem/worktrees/phase-5` | Retrieval, bitemporal, diff, citations, Py/TS conformance (Py + TS) |
| 6 | `phase-6-runtime-cli-mcp` | `/home/ansh/tigermem/worktrees/phase-6` | Runtime config, CLI, MCP server (Py + TS) |
| 7 | `phase-7-code-sync-tg-native` | `/home/ansh/tigermem/worktrees/phase-7` | Folder sync, code graph, GSQL MPP accelerators, TigerVector hook, schema exporter |

## Non-Negotiable Engineering Rules

1. **Real code from day 0:** Zero fake/mock/placeholder implementations, zero `TODO` stubs returning hardcoded data, zero dead code. (Test suites may use deterministic fake `LLMClient`/`Embedder` objects for testing LLM/embedder tiers without paid API calls.)
2. **Clean-room from scratch:** Write original TigerMem code following `srs.md` and the canonical architecture.
3. **Strict file ownership:** Only create/edit files assigned to your phase. Never edit `todo.md` (owned exclusively by the Todo Tracker agent).
4. **Tests for everything:** Every module ships with real, runnable unit tests (and integration/contract tests where applicable). Run your tests before pushing.
5. **Commit & push discipline:** Commit every logical unit with short one-line conventional commit messages and push to `origin/<your-branch>`. Never force-push `main`.
6. **Security:** Never hardcode, log, or echo Savanna Cloud tokens, secrets, passwords, or credentialed URIs.
