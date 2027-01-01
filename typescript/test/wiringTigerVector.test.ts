import assert from "node:assert/strict";
import * as fs from "node:fs";
import * as http from "node:http";
import * as os from "node:os";
import * as path from "node:path";
import { describe, it } from "node:test";
import { main as cliMain } from "../src/cli.js";
import { TigerMem } from "../src/client.js";
import { ValidationError } from "../src/errors.js";
import { contentHash as idsContentHash } from "../src/ids.js";
import { retrieve, retrieveFromData } from "../src/retrieval.js";
import { StoreError } from "../src/stores/docRows.js";
import { SQLiteStore } from "../src/stores/sqlite.js";
import { TigerGraphStore } from "../src/stores/tigergraph.js";
import { normalizeText, contentHash as syncContentHash } from "../src/sync.js";
import { CEILINGS, LADDERS, PRESETS, clamp, requireTier } from "../src/tiers.js";

const mockEmbedder = {
  embed(texts: readonly string[]): number[][] {
    return texts.map(() => [1.0, 0.0, 0.0]);
  },
};

function startServer(
  handler: (method: string, url: string, body: unknown) => [number, Record<string, unknown>],
): Promise<{
  server: http.Server;
  url: string;
  recorded: Array<{ method: string; path: string; body: unknown }>;
}> {
  const recorded: Array<{ method: string; path: string; body: unknown }> = [];
  const server = http.createServer((req, res) => {
    const chunks: Buffer[] = [];
    req.on("data", (c) => chunks.push(c as Buffer));
    req.on("end", () => {
      const raw = Buffer.concat(chunks).toString("utf8");
      const body = raw.trim() ? JSON.parse(raw) : null;
      const reqPath = req.url ?? "/";
      recorded.push({ method: req.method ?? "GET", path: reqPath, body });
      const [status, payload] = handler(req.method ?? "GET", reqPath, body);
      const out = JSON.stringify(payload);
      res.writeHead(status, {
        "Content-Type": "application/json",
        "Content-Length": Buffer.byteLength(out),
      });
      res.end(out);
    });
  });
  return new Promise((resolve) => {
    server.listen(0, "127.0.0.1", () => {
      const addr = server.address() as { port: number };
      resolve({ server, url: `http://127.0.0.1:${addr.port}`, recorded });
    });
  });
}

describe("wiring, TigerVector seeding, and CLI export", () => {
  it("supports tigervector opt-in on seeds ladder matching Python", () => {
    assert.ok(LADDERS.seeds.includes("tigervector"));
    assert.equal(PRESETS.max.seeds, "embeddings");
    assert.equal(CEILINGS.balanced.seeds, "synonyms");
    assert.equal(CEILINGS.max.seeds, "tigervector");
    assert.doesNotThrow(() => requireTier("seeds", "tigervector"));
    assert.equal(clamp("seeds", "tigervector", "light"), "bm25");
    assert.equal(clamp("seeds", "tigervector", "balanced"), "synonyms");
    assert.equal(clamp("seeds", "tigervector", "max"), "tigervector");
  });

  it("reuses ids.ts BLAKE2b-96 helper in sync.ts", () => {
    const raw = "\ufeffHello\r\nTigerMem\r\n";
    const expected = idsContentHash(new TextEncoder().encode(normalizeText(raw)));
    assert.equal(syncContentHash(raw), expected);
    assert.equal(syncContentHash(raw).length, 24);
  });

  it("upsertEmbeddings and vectorSearch hit RESTPP and tm_vector_search cleanly", async () => {
    const { server, url, recorded } = await startServer((_method, reqPath) => {
      if (reqPath.startsWith("/restpp/graph/")) {
        return [200, { error: false, results: [{ accepted_vertices: 2 }] }];
      }
      if (reqPath.endsWith("/tm_vector_search")) {
        return [
          200,
          {
            error: false,
            results: [
              {
                seeds: [
                  {
                    node_id: "person:alice",
                    label: "Entity",
                    score: 0.91,
                    hop: 0,
                    doc: JSON.stringify({ name: "Alice" }),
                  },
                ],
              },
            ],
          },
        ];
      }
      return [404, { error: true, message: "not found" }];
    });
    const store = new TigerGraphStore({
      host: url,
      graph: "tigermem",
      allowHttp: true,
      maxRetries: 0,
    });
    try {
      const count = await store.upsertEmbeddings("ns1", {
        "person:alice": [0.1, 0.2, 0.3],
        "org:acme": [0.4, 0.5, 0.6],
      });
      assert.equal(count, 2);
      const body0 = recorded[0].body as Record<
        string,
        Record<string, Record<string, Record<string, { value: number[] }>>>
      >;
      assert.deepEqual(
        body0.vertices.TMNode["ns1\x1fEntity\x1fperson:alice"].embedding.value,
        [0.1, 0.2, 0.3],
      );

      const hits = await store.vectorSearch("ns1", [0.1, 0.2, 0.3], {
        topK: 5,
        expandDepth: 1,
        edgeTypes: ["WORKS_AT"],
      });
      assert.equal(hits.length, 1);
      assert.equal(hits[0].node_id, "person:alice");
      assert.equal(hits[0].score, 0.91);
      assert.deepEqual(hits[0].properties, { name: "Alice" });

      await assert.rejects(
        () => store.upsertEmbeddings("ns1", { a: [1, 2], b: [1] }),
        (err: unknown) => err instanceof StoreError && err.code === "invalid_input",
      );
    } finally {
      await store.close();
      server.close();
    }
  });

  it("raises coded StoreError when TigerVector is not configured", async () => {
    const { server, url } = await startServer((_method, reqPath) => {
      if (reqPath.startsWith("/restpp/graph/")) {
        return [400, { error: true, message: "Unknown attribute 'embedding' on TMNode" }];
      }
      if (reqPath.endsWith("/tm_vector_search")) {
        return [404, { error: true, message: "Query tm_vector_search is not installed" }];
      }
      return [404, { error: true, message: "not found" }];
    });
    const store = new TigerGraphStore({
      host: url,
      graph: "tigermem",
      allowHttp: true,
      maxRetries: 0,
    });
    try {
      await assert.rejects(
        () => store.upsertEmbeddings("ns1", { "person:alice": [0.1, 0.2] }),
        (err: unknown) => err instanceof StoreError && err.code === "tigervector_not_configured",
      );
      await assert.rejects(
        () => store.vectorSearch("ns1", [0.1, 0.2]),
        (err: unknown) => err instanceof StoreError && err.code === "tigervector_not_configured",
      );
    } finally {
      await store.close();
      server.close();
    }
  });

  it("validates seeds='tigervector' on unsupported stores and sync retrieval", async () => {
    assert.throws(
      () => retrieveFromData("alice", [], [], { seeds: "tigervector", embedder: mockEmbedder }),
      (err: unknown) => err instanceof ValidationError && err.field === "seeds",
    );
    const sqlite = new SQLiteStore(":memory:");
    await sqlite.initialize();
    try {
      await assert.rejects(
        () =>
          retrieve(sqlite as never, "ns1", "alice", {
            seeds: "tigervector",
            embedder: mockEmbedder,
          }),
        (err: unknown) => err instanceof ValidationError && err.field === "seeds",
      );
    } finally {
      await sqlite.close();
    }
  });

  it("runs export-typed-schema CLI to stdout and files", async () => {
    const tbox = {
      entity_types: {
        person: { properties: { name: "string" } },
        organization: { properties: { name: "string" } },
      },
      relation_types: {
        WORKS_AT: { from_types: ["person"], to_types: ["organization"] },
      },
    };
    const schemaJson = JSON.stringify(tbox);
    const chunks: string[] = [];
    const origWrite = process.stdout.write.bind(process.stdout);
    process.stdout.write = ((chunk: string | Uint8Array) => {
      chunks.push(String(chunk));
      return true;
    }) as typeof process.stdout.write;
    try {
      const rc = await cliMain([
        "export-typed-schema",
        "--schema-json",
        schemaJson,
        "--graph-name",
        "DemoTyped",
      ]);
      assert.equal(rc, 0);
      const out = chunks.join("");
      assert.ok(out.includes("CREATE VERTEX Person"));
      assert.ok(out.includes("WORKS_AT"));

      chunks.length = 0;
      const tmpDir = fs.mkdtempSync(path.join(os.tmpdir(), "tm-gsql-"));
      try {
        const rc2 = await cliMain([
          "export-typed-schema",
          "--schema-json",
          schemaJson,
          "--graph-name",
          "DemoTyped",
          "--vector-dim",
          "384",
          "--output-dir",
          tmpDir,
        ]);
        assert.equal(rc2, 0);
        const written = JSON.parse(chunks.join("")) as Record<string, string>;
        assert.ok(fs.existsSync(written.schema));
        assert.ok(fs.existsSync(written.loading_job));
        assert.ok(fs.existsSync(written.vectors));
      } finally {
        fs.rmSync(tmpDir, { recursive: true, force: true });
      }
    } finally {
      process.stdout.write = origWrite;
    }
  });

  it("runs TigerMem e2e insert -> retrieve -> diff -> checkCitations and ops regression on SQLiteStore", async () => {
    const store = new SQLiteStore(":memory:");
    const mem = new TigerMem(store as never, { ns: "demo" });
    await mem.initialize();
    try {
      const ins = await mem.insert.facts({
        entities: [
          { type: "person", name: "Alice" },
          { type: "organization", name: "Acme" },
        ],
        relations: [
          {
            fromId: "person:alice",
            type: "WORKS_AT",
            toId: "organization:acme",
            eventTime: "2026-06-01T00:00:00Z",
          },
        ],
        sourceId: "src-1",
      });
      assert.equal(ins.entitiesUpserted, 2);
      assert.equal(ins.relationsUpserted, 1);

      await mem.insert.text("Alice works at Acme Corporation.", { sourceId: "src-text-1" });

      const res = await mem.retrieve("Alice Acme", { numbered: true });
      assert.ok(res.items.length >= 1);

      const hits = await mem.search("Alice");
      assert.ok(hits.length >= 1);

      const nbrs = await mem.neighbors("person:alice");
      assert.ok(nbrs.some((n) => n.entity_id === "organization:acme"));

      const p = await mem.shortestPath("person:alice", "organization:acme");
      assert.ok(p !== null && p.hops === 1);

      const diffRes = await mem.diff("2020-01-01T00:00:00Z", { timeline: true });
      assert.ok(diffRes.added_nodes.length >= 2);

      const ans = await mem.checkAnswerable("Where does Alice work?");
      assert.equal(ans.answerable, true);

      const cit = mem.checkCitations("Alice works at Acme [1].", res);
      assert.ok(cit.cited_indices.length >= 1);

      // Regression check for Dev Agent 1 bug #2: findEntities on SQLiteStore
      const found = await mem.entities.find("Alice");
      assert.ok(found.length >= 1, `Expected foundEntities >= 1, got ${found.length}`);
    } finally {
      await mem.close();
    }
  });
});
