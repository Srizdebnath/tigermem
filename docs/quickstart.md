# Quickstart

TigerMem works out of the box with **zero external services** using the built-in `SQLiteStore`, and switches to **TigerGraph Savanna Cloud** by swapping the store to `TigerGraphStore` (see [savanna.md](savanna.md)).

## Install

### Python (`>= 3.10`)

```bash
pip install tigermem
# From a source checkout:
pip install -e ".[dev]"
```

Optional extras: `tokenizer`, `ner`, `mcp`, `code`, or `all`. The core install already includes the SQLite and TigerGraph HTTP store backends.

### TypeScript (`Node >= 22.5`)

```bash
npm install @tigermem/sdk
```

`SQLiteStore` in TypeScript uses Node's built-in `node:sqlite` (Node 22.5+ / 24+ recommended).

## Offline Example (Python)

Run [`examples/python_quickstart.py`](../examples/python_quickstart.py):

```bash
python examples/python_quickstart.py
```

Core usage:

```python
import asyncio
from tigermem import TigerMem
from tigermem.stores import SQLiteStore
from tigermem.retrieval import retrieve


async def main() -> None:
    store = SQLiteStore(":memory:")
    async with TigerMem(store, ns="quickstart", preset="light") as mem:
        alice = (await mem.entities.create("Person", "Alice", properties={"role": "Principal Engineer"}))["entity"]
        acme = (await mem.entities.create("Organization", "Acme"))["entity"]
        await mem.relations.create(alice["id"], "WORKS_AT", acme["id"], event_time="2025-01-15T00:00:00Z")

        found = await mem.entities.find("Alice")
        result = await retrieve(store, "quickstart", "Who works at Acme?")
        print(found, result)


asyncio.run(main())
```

For synchronous scripts and notebooks, use `SyncTigerMem` instead of `TigerMem`.

## Offline Example (TypeScript)

Run [`examples/typescript_quickstart.ts`](../examples/typescript_quickstart.ts):

```bash
node --import tsx examples/typescript_quickstart.ts
```

Core usage:

```ts
import { TigerMem } from "../typescript/src/client.ts";
import { SQLiteStore } from "../typescript/src/stores/sqlite.ts";

const store = new SQLiteStore(":memory:");
const mem = new TigerMem(store, { ns: "quickstart", preset: "light" });

await mem.initialize();
try {
  const { entity: alice } = await mem.entities.create("Person", "Alice", {
    properties: { role: "Principal Engineer" },
  });
  const { entity: acme } = await mem.entities.create("Organization", "Acme");
  await mem.relations.create(alice.id, "WORKS_AT", acme.id, {
    event_time: "2025-01-15T00:00:00Z",
  });
  console.log(await mem.entities.find("Alice"));
} finally {
  await mem.close();
}
```

## CLI Quickstart

```bash
tigermem --store sqlite init --dry-run
tigermem --store sqlite doctor
tigermem --store sqlite --namespace demo entity list
```

See [cli.md](cli.md) for the full command reference and [mcp.md](mcp.md) to connect AI coding agents over stdio MCP.
