<p align="center">
  <img src="https://raw.githubusercontent.com/Srizdebnath/tigermem/main/docs/images/tigermem-logo.jpg" alt="TigerMem Logo" width="480" />
</p>

<h1 align="center">TigerMem</h1>

**TigerMem** is an open-source, TigerGraph-native **temporal context and knowledge graph framework** for AI agents and applications. It turns unstructured text, documentation, and source code into a versioned, source-backed context graph that can be queried through Python, TypeScript, CLI, and MCP.

## Vision

Flat vector retrieval loses relationships, provenance, and change over time. TigerMem gives agents a durable, queryable memory layer built specifically around TigerGraph's architecture:

- **Context graph, not just flat RAG:** Model entities, typed relations, preferences, decisions, source passages, evidence quotes, and bitemporal validity (`as_of` / `known_at`).
- **Deterministic and idempotent:** Content-addressed source versions, canonical IDs, and idempotent upserts across retries.
- **Free and deterministic by default:** Capability ladders (`light` / `balanced` / `max` with a `max_tier` ceiling) keep the default tiers free of mandatory LLM or embedding calls.
- **TigerGraph-native design:** Fixed generic `TMNode` / `TMEdge` schema eliminates DDL churn while using edge discriminators (`edge_key`) for native bitemporal version history and MPP-ready GSQL queries.
- **Dual-SDK parity:** Python 3.10+ (`tigermem`) and TypeScript / Node 22.5+ (`@tigermem/sdk`) share identical wire formats and ID derivation, verified by conformance tests.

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
| `seeds` | `bm25`, `synonyms`, `embeddings`, `tigervector` | `synonyms` |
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
pip install "tigermem[tokenizer]"    # tiktoken chunking
pip install "tigermem[ner]"          # spaCy NER extractor
pip install "tigermem[mcp]"          # MCP server
pip install "tigermem[code]"         # tree-sitter code graph indexer
pip install "tigermem[all]"          # all optional features
```

### TypeScript (`Node >= 22.5`)

```bash
npm install @tigermem/sdk
```

## Quickstarts

### Python Quickstart

```python
import asyncio
from tigermem import GraphSettings, open_client


async def main() -> None:
    settings = GraphSettings.from_env()  # reads TIGERMEM_* env vars
    async with open_client(settings) as mem:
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

## Benchmarks

Measured on **2027-01-01** with [`scripts/benchmark_savanna.py`](scripts/benchmark_savanna.py) against two real backends: an in-memory `SQLiteStore` and a live **TigerGraph Savanna Cloud** workspace (TigerGraph 4.x, graph `tigermem`, schema from [`gsql/schema.gsql`](gsql/schema.gsql), RESTPP/GSQL over HTTPS). Every number below is read directly from the benchmark's JSON output — nothing is simulated.

**Workload:** 200 nodes, 400 directed `LINKS_TO` edges (2 per node), 50 single-hop `child_nodes` queries and 50 two-hop queries, batch size 50, seed 42, followed by the full `run_store_contract` round trip.

<p align="center">
  <img src="https://raw.githubusercontent.com/Srizdebnath/tigermem/main/docs/images/benchmark-throughput.svg" alt="Ingest throughput: SQLiteStore vs TigerGraph Savanna Cloud" />
</p>

<p align="center">
  <img src="https://raw.githubusercontent.com/Srizdebnath/tigermem/main/docs/images/benchmark-latency.svg" alt="Retrieval latency: SQLiteStore vs TigerGraph Savanna Cloud" />
</p>

| Metric | SQLiteStore (`:memory:`) | TigerGraph Savanna Cloud |
| --- | ---: | ---: |
| Node ingest (200 nodes) | 2.21 ms · 90,578 nodes/s | 12,344.82 ms · 16.2 nodes/s |
| Edge ingest (400 edges) | 13.52 ms · 29,579.4 edges/s | 27,781.20 ms · 14.4 edges/s |
| Single-hop latency p50 / p95 / p99 | 0.020 / 0.024 / 0.172 ms | 7,163.245 / 12,337.831 / 16,192.641 ms |
| Two-hop latency p50 / p95 / p99 | 0.059 / 0.075 / 0.079 ms | 22,386.793 / 30,492.714 / 31,689.585 ms |
| `store_contract` round trip | 2.29 ms | 111,980.51 ms |

**Reading these numbers:** the SQLite column measures local in-process execution of the same `GraphStore` calls. The Savanna Cloud column is dominated by per-call HTTPS round trips from a single developer machine to the public Savanna workspace in that region: every `child_nodes` call is a RESTPP/GSQL request, and the full contract suite issues dozens of sequential requests. It reflects end-to-end client-observed latency for this workspace, not TigerGraph's server-side throughput ceiling; co-locating the client with the workspace and tuning the MPP queries will move it down. Both runs use identical code paths, IDs, and assertions.

**Reproduce:**

```bash
# 1. Local SQLiteStore
python scripts/benchmark_savanna.py --sqlite --json > /tmp/tigermem-sqlite.json

# 2. Live TigerGraph Savanna Cloud
set -a && source .env && set +a
python scripts/benchmark_savanna.py --json > /tmp/tigermem-savanna.json

# 3. Regenerate the SVG charts above
python scripts/make_benchmark_charts.py \
  /tmp/tigermem-sqlite.json /tmp/tigermem-savanna.json docs/images/
```

**Savanna Cloud workspace proof:** the live workspace and applied schema used for the run, captured in TigerGraph Cloud / GraphStudio:

<p align="center">
  <img src="https://raw.githubusercontent.com/Srizdebnath/tigermem/main/docs/images/savanna-workspace.png" alt="TigerGraph Savanna Cloud workspace running" width="720" />
</p>

<p align="center">
  <img src="https://raw.githubusercontent.com/Srizdebnath/tigermem/main/docs/images/savanna-schema.png" alt="TigerGraph Savanna Cloud schema" width="720" />
</p>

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
