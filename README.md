<p align="center">
  <img src="docs/images/tigermem-logo.jpg" alt="TigerMem Logo" width="480" />
</p>

<h1 align="center">TigerMem</h1>

**TigerMem** is an open-source, TigerGraph-native **temporal context and knowledge graph framework** for AI agents and applications. It turns unstructured text, documentation, and source code into a versioned, source-backed context graph that can be queried through Python, TypeScript, CLI, and MCP.

## Vision

Flat vector retrieval loses relationships, provenance, and change over time. TigerMem gives agents a durable, queryable memory layer built specifically around TigerGraph's architecture:

- **Context graph, not just flat RAG:** Model entities, typed relations, preferences, decisions, source passages, evidence quotes, and bitemporal validity (`as_of` / `known_at`).
- **Deterministic and idempotent:** Content-addressed source versions, canonical IDs, and idempotent upserts across retries.
- **Free and deterministic by default:** Capability ladders (`light` / `balanced` / `max` with a `max_tier` ceiling) keep the default tiers free of mandatory LLM or embedding calls.
- **TigerGraph-native design:** Fixed generic `TMNode` / `TMEdge` schema eliminates DDL churn while using edge discriminators (`edge_key`) for native bitemporal version history and MPP-ready GSQL queries.
- **Dual-SDK parity:** Python 3.10+ (`tigermem`) and TypeScript / Node 20+ (`@tigermem/sdk`) share identical wire formats and ID derivation, verified by conformance tests.

## Architecture

```text
+-----------------------------------------------------------------+
|  Surfaces:  Python SDK  |  TypeScript SDK  |  CLI  |  MCP       |
|  (Byte-for-byte parity enforced via conformance test pair)      |
+-------------------------------+---------------------------------+
                                |
                                v
+-----------------------------------------------------------------+
|  Runtime & Config (TIGERMEM_* environment variables)            |
+-------------------------------+---------------------------------+
                                |
                                v
+-----------------------------------------------------------------+
|  Core SDK Logic (backend-agnostic, Py + TS parity)              |
|  ids | models | tiers | schema | ops | extraction | resolution  |
|  contradiction | retrieval | citations | code | sync | errors   |
+-------------------------------+---------------------------------+
                                |
                                v
+-----------------------------------------------------------------+
|  GraphStore Protocol                                            |
|  - TigerGraphStore (primary: Savanna Cloud RESTPP/GSQL/Cypher)  |
|  - SQLiteStore     (offline unit tests & fast local CI)         |
+-----------------------------------------------------------------+
```

### Capability Ladders

| Capability | Ladder | Default (`balanced`) |
|---|---|---|
| `extraction` | `off`, `regex`, `spacy`, `llm` | `spacy` |
| `resolution` | `exact`, `default`, `fuzzy`, `llm` | `default` |
| `contradiction` | `off`, `warn`, `supersede`, `llm` | `warn` |
| `seeds` | `bm25`, `synonyms`, `embeddings` | `synonyms` |
| `traversal` | `bfs`, `dfs`, `ppr` | `bfs` |
| `rerank` | `off`, `lexical`, `embeddings` | `off` |

## Savanna Cloud Setup

TigerMem targets **TigerGraph Savanna Cloud** as its primary graph backend. Copy `.env.example` to `.env` and populate your workspace credentials:

```bash
cp .env.example .env
```

```env
TIGERMEM_TG_HOST=https://your-workspace.i.tgcloud.io
TIGERMEM_TG_GRAPH=tigermem
TIGERMEM_TG_TOKEN=your-bearer-token
# Optional if minting tokens dynamically instead of supplying TIGERMEM_TG_TOKEN:
TIGERMEM_TG_SECRET=
TIGERMEM_TG_PORT=443
```

> Never commit `.env` files, bearer tokens, or secrets to version control.

## Installation

### Python (`>= 3.10`)

```bash
# Core SDK (minimal dependencies: pydantic + httpx)
pip install tigermem

# Optional extras
pip install "tigermem[tigergraph]"   # pyTigerGraph support
pip install "tigermem[llm]"          # instructor + litellm extractors
pip install "tigermem[tokenizer]"    # tiktoken chunking
pip install "tigermem[ner]"          # spaCy NER extractor
pip install "tigermem[mcp]"          # MCP server
pip install "tigermem[code]"         # tree-sitter code graph indexer
pip install "tigermem[otel]"         # OpenTelemetry instrumentation
pip install "tigermem[all]"          # all optional features
```

### TypeScript (`Node >= 20`)

```bash
npm install @tigermem/sdk
```

## Quickstarts

### Python Quickstart

```python
import asyncio
from tigermem import TigerMem, TigerGraphStore


async def main() -> None:
    store = TigerGraphStore.from_env()
    async with TigerMem(store=store, ns="demo") as mem:
        await mem.insert.text(
            "Alice joined Acme as Principal Engineer in 2025.",
            source_id="team-notes",
        )
        result = await mem.retrieve("Who works at Acme?")
        print(result.context)


asyncio.run(main())
```

### TypeScript Quickstart

```ts
import { TigerGraphStore, TigerMem } from "@tigermem/sdk";

const store = TigerGraphStore.fromEnv();
const mem = new TigerMem({ store, ns: "demo" });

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

## Development

```bash
make dev          # Install Python and TypeScript dev dependencies
make lint         # Run ruff, pyright, biome, and tsc --noEmit
make test         # Run Python, TypeScript, and conformance suites
make build        # Build Python wheel/sdist and TypeScript dist
```

See [CONTRIBUTING.md](CONTRIBUTING.md) for workflow conventions and [STRUCTURE.md](STRUCTURE.md) for the canonical repository layout.

## License

Licensed under the [Apache License 2.0](LICENSE).
