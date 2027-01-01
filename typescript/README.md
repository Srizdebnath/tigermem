# @tigermem/sdk

[![npm](https://img.shields.io/npm/v/@tigermem/sdk.svg)](https://www.npmjs.com/package/@tigermem/sdk)
[![License: Apache-2.0](https://img.shields.io/badge/License-Apache%202.0-blue.svg)](https://github.com/Srizdebnath/tigermem/blob/main/LICENSE)

**TigerMem** is an open-source, TigerGraph-native **temporal context and knowledge graph SDK** for TypeScript and Node.js (Node >= 22.5). It turns unstructured text, documentation, and source code into a versioned, source-backed context graph that can be queried through this SDK, a CLI, MCP, and the companion Python package [`tigermem`](https://pypi.org/project/tigermem/).

This package is the TypeScript mirror of the Python SDK: identical wire formats, ID derivation, and conformance-tested behavior.

## Installation

```bash
npm install @tigermem/sdk
```

## Quickstart

```ts
import { GraphSettings, openClient } from "@tigermem/sdk";

const mem = await openClient(GraphSettings.fromEnv());

await mem.initialize();
try {
  await mem.insert.text(
    "Alice joined Acme as Principal Engineer in 2025.",
    { sourceId: "team-notes" },
  );
  const result = await mem.retrieve("Who works at Acme?");
  console.log(result.context);
} finally {
  await mem.close();
}
```

Configure the TigerGraph Savanna Cloud connection through environment variables:

```env
TIGERMEM_TG_HOST=https://your-workspace.i.tgcloud.io
TIGERMEM_TG_GRAPH=tigermem
TIGERMEM_TG_TOKEN=your-bearer-token
```

A zero-dependency `SQLiteStore` is also available for local, offline use and tests.

## CLI

```bash
npx -p @tigermem/sdk tigermem --help
```

## What is inside

- **Core SDK:** deterministic content-addressed IDs, bitemporal entities/relations/preferences/decisions, sources, extraction, resolution, contradiction handling, retrieval, citations, and explainability.
- **Stores:** `TigerGraphStore` (RESTPP + GSQL 4.x + TigerVector) and `SQLiteStore` (local).
- **Code graph & sync:** incremental filesystem sync, multi-language code graph extraction, and impact analysis.
- **CLI & MCP:** JSON-RPC 2.0 MCP server and command-line tooling mirrored with the Python package.

## Benchmarks

The repository README contains measured ingest-throughput and retrieval-latency charts for both `SQLiteStore` and live TigerGraph Savanna Cloud, with the raw workload, numbers, methodology, and reproduction commands: <https://github.com/Srizdebnath/tigermem#benchmarks>

## Links

- Repository and documentation: <https://github.com/Srizdebnath/tigermem>
- Python package: <https://pypi.org/project/tigermem/>

## License

Licensed under the [Apache License 2.0](LICENSE).
