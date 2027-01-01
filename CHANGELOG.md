# Changelog

All notable changes to this project will be documented in this file.

The format is based on [Keep a Changelog](https://keepachangelog.com/en/1.1.0/),
and this project adheres to [Semantic Versioning](https://semver.org/spec/v2.0.0.html).

## [Unreleased]

## [0.1.3] - 2027-01-01

### Fixed
- TypeScript SDK `VERSION` constant now matches `package.json` (`0.1.3`); a regression test reads `package.json` so the constant cannot drift again.

## [0.1.2] - 2027-01-01

### Changed
- TypeScript SDK now requires Node `>=22.5` (the version that provides the built-in `node:sqlite` used by `SQLiteStore`); CI runs Node 22 and 24.
- Added measured SQLiteStore vs TigerGraph Savanna Cloud benchmark charts, numbers, methodology, reproduction commands, and Savanna proof screenshots to the README.

### Fixed
- CI conformance workflow now runs `tsx` from the `typescript/` directory, matching `make conformance`, instead of failing to resolve `tsx` from the repository root.
- Publish workflow skips PyPI/npm upload when the tag's version is already published, so re-runs and local first-publishes are idempotent.

## [0.1.1] - 2027-01-01

### Fixed
- TypeScript CLI entrypoint now resolves its main-module guard through `realpath`, so `npx -p @tigermem/sdk tigermem` and other `.bin` symlink invocations execute instead of exiting silently. `tigermem --help` now exits 0 and a bare invocation prints usage to stderr with exit code 2, matching the Python CLI. Added a symlink-invocation regression test.

## [0.1.0] - 2027-01-01

### Added
- **Core contracts & parity (Python + TypeScript):** Deterministic NFC/BLAKE2b-96 IDs, typed domain models, 24-primitive `GraphPrimitives` protocol, structured error hierarchy with automatic secret redaction, read-only Cypher guard, ontology term normalization, and cost-tier clamping.
- **Storage layer:** `SQLiteStore` (zero-dependency local/memory backend) and `TigerGraphStore` (RESTPP + GSQL 4.x backend with automatic secret-to-token exchange, typed `TMNode`/`TMEdge` schema with `REVERSE_EDGE`, and TigerVector embedding sync & `vector_search`).
- **Core ops & schema:** Bitemporal entity/relation/preference/decision lifecycle, source versioning/diff/forget, certification locks, merge/unmerge with edge rewriting, schema validation (`off`/`warn`/`strict`), and ontology migration helpers.
- **Extraction & resolution:** Token/Markdown chunking, deterministic regex extractor, optional LLM structured extraction, entity resolution ladder, contradiction detection, and incremental `insert.text`.
- **Retrieval & trust:** Okapi BM25, synonym expansion, opt-in `tigervector` seed tier, bitemporal filtering, `skip_hubs`, deterministic token-budgeted packing, citation checks, shortest path, and explainability.
- **Runtime, CLI, MCP & client:** `GraphSettings`, `TigerMem` client with convenience methods (`insert`, `retrieve`, `diff`, `check_citations`), full CLI including `export-typed-schema`, and JSON-RPC 2.0 `MCPServer` with session-deduplicated `ToolError` hints.
- **Code graph, sync & GSQL native:** Incremental filesystem sync reusing BLAKE2b-96 hashing, multi-language code graph extraction & impact analysis, and typed GSQL/TigerVector DDL exporter.
- **Hardening, benchmarks & release:** Deterministic fuzz/property tests (`tests/test_hardening.py`, `typescript/test/hardening.test.ts`), `scripts/benchmark_savanna.py` (`--sqlite` & live Savanna Cloud), offline Python/TypeScript quickstart examples, 8 guides under `docs/`, dynamic Hatch versioning, and tag-gated PyPI OIDC + npm publish workflow (`.github/workflows/publish.yml`).

### Fixed
- Renamed GSQL reserved `count` alias to `cnt` in `tm_nodes.gsql` / `tm_edges.gsql` (with backward-compatible client fallback) and removed redundant `@@matched = SELECT` for Savanna 4.x compilation.
- Aligned `create_edge` / `createEdge` and `deleteEdges` argument order across `src/tigermem/_ops.py`, `typescript/src/ops.ts`, and test fixtures so relations/preferences/decisions/sources persist and list accurately on `SQLiteStore` and `TigerGraphStore`.
- Demoted prior `is_current=True` edge revisions to `is_current=False` on `TigerGraphStore.create_edge` / `createEdge` when inserting a new current revision.
