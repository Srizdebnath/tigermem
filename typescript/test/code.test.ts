import assert from "node:assert/strict";
import { execFileSync } from "node:child_process";
import { mkdir, mkdtemp, rm, symlink, unlink, writeFile } from "node:fs/promises";
import os from "node:os";
import path from "node:path";
import test from "node:test";
import { atCommit, codeEndpoints, codeImpact, codeUnused, indexCode } from "../src/code/graph.js";
import { CodeParseError, parseFile, supportedLanguages } from "../src/code/parser.js";
import { loadScipIndex, loadScipJson, loadScipProtobuf } from "../src/code/scip.js";
import { exportTypedSchema, mapPropertyType } from "../src/exportTgSchema.js";
import {
  PathContainmentError,
  contentHash,
  normalizeText,
  resolveWithinWorkspace,
  syncFolder,
} from "../src/sync.js";

test("sync: content hash ignores CRLF and leading BOM (matches Python blake2b-96)", () => {
  const a = "\ufeffHello\r\nWorld\r\n";
  const b = "Hello\nWorld\n";
  const c = "Hello\rWorld\r";
  assert.equal(normalizeText(a), b);
  assert.equal(contentHash(a), contentHash(b));
  assert.equal(contentHash(b), contentHash(c));
  assert.equal(contentHash(b).length, 24);
});

test("sync: incremental add, unchanged, dryRun, update, removeMissing", async () => {
  const root = await mkdtemp(path.join(os.tmpdir(), "tm-sync-"));
  try {
    await writeFile(path.join(root, "notes.md"), "# Notes\nFirst version.\n", "utf8");
    await mkdir(path.join(root, "docs"));
    await writeFile(path.join(root, "docs", "arch.txt"), "Architecture overview.\n", "utf8");
    await writeFile(path.join(root, "ignore.py"), "print('skip')\n", "utf8");
    const statePath = path.join(root, ".tigermem-sync.json");

    const ingested: string[] = [];
    const removed: string[] = [];
    const opts = {
      statePath,
      ingestFn: (_text: string, o: { sourceId: string }) => {
        ingested.push(o.sourceId);
      },
      removeFn: (sourceId: string) => {
        removed.push(sourceId);
      },
    };

    const r1 = await syncFolder(root, opts);
    assert.deepEqual(r1.added, ["docs/arch.txt", "notes.md"]);
    assert.equal(ingested.length, 2);

    // Line-ending change only remains unchanged.
    await writeFile(path.join(root, "notes.md"), "\ufeff# Notes\r\nFirst version.\r\n", "utf8");
    ingested.length = 0;
    const r2 = await syncFolder(root, opts);
    assert.deepEqual(r2.unchanged, ["docs/arch.txt", "notes.md"]);
    assert.equal(ingested.length, 0);

    // Modify one file, delete another, dry-run first.
    await writeFile(path.join(root, "notes.md"), "# Notes\nSecond version.\n", "utf8");
    await unlink(path.join(root, "docs", "arch.txt"));
    const dry = await syncFolder(root, { ...opts, removeMissing: true, dryRun: true });
    assert.equal(dry.dryRun, true);
    assert.deepEqual(dry.updated, ["notes.md"]);
    assert.deepEqual(dry.removed, ["docs/arch.txt"]);
    assert.equal(ingested.length, 0);
    assert.equal(removed.length, 0);

    const r3 = await syncFolder(root, { ...opts, removeMissing: true });
    assert.deepEqual(r3.updated, ["notes.md"]);
    assert.deepEqual(r3.removed, ["docs/arch.txt"]);
    assert.deepEqual(ingested, ["file:notes.md"]);
    assert.deepEqual(removed, ["file:docs/arch.txt"]);
  } finally {
    await rm(root, { recursive: true, force: true });
  }
});

test("sync: rejects path traversal, absolute escape, NUL byte, and symlink escape", async () => {
  const root = await mkdtemp(path.join(os.tmpdir(), "tm-ws-"));
  const outside = await mkdtemp(path.join(os.tmpdir(), "tm-out-"));
  try {
    const secret = path.join(outside, "secret.md");
    await writeFile(secret, "secret\n", "utf8");

    await assert.rejects(() => resolveWithinWorkspace("../escape.md", root), PathContainmentError);
    await assert.rejects(() => resolveWithinWorkspace(secret, root), PathContainmentError);
    await assert.rejects(() => resolveWithinWorkspace("ok.md\0.txt", root), PathContainmentError);

    const link = path.join(root, "leak.md");
    await symlink(secret, link);
    await assert.rejects(() => resolveWithinWorkspace(link, root), PathContainmentError);

    await writeFile(path.join(root, "safe.md"), "ok\n", "utf8");
    const res = await syncFolder(root, { dryRun: true });
    assert.deepEqual(res.added, ["safe.md"]);
    assert.deepEqual(res.skippedOutsideWorkspace, ["leak.md"]);
  } finally {
    await rm(root, { recursive: true, force: true });
    await rm(outside, { recursive: true, force: true });
  }
});

test("exportTgSchema: emits typed DDL, reverse edges, TigerVector DDL, and loading job", () => {
  assert.equal(mapPropertyType("string"), "STRING");
  assert.equal(mapPropertyType("int"), "INT");
  assert.equal(mapPropertyType("float"), "DOUBLE");
  assert.equal(mapPropertyType("list"), "LIST<STRING>");

  const exported = exportTypedSchema(
    {
      entity_types: {
        person: { properties: { age: "int", email: "string" } },
        select: { properties: { score: "float" } },
      },
      relation_types: {
        works_with: {
          from_types: ["person"],
          to_types: ["person"],
          properties: { since: "datetime" },
        },
      },
    },
    { graphName: "AcmeGraph", vectorDim: 1536 },
  );

  assert.match(exported.schemaDdl, /CREATE VERTEX Person \(/);
  assert.match(exported.schemaDdl, /CREATE VERTEX TMSelect \(/);
  assert.match(exported.schemaDdl, /DISCRIMINATOR \(edge_key STRING\)/);
  assert.match(exported.schemaDdl, /WITH REVERSE_EDGE="rev_WORKS_WITH";/);
  assert.match(exported.loadingJobDdl, /CREATE LOADING JOB load_tigermem_projection/);
  assert.ok(exported.vectorDdl);
  assert.match(exported.vectorDdl ?? "", /DIMENSION=1536, INDEX_TYPE="HNSW", METRIC="COSINE"/);
});

test("code: 18 languages, TS parsing, impact, unused, endpoints, GSQL fallback, and SCIP", async () => {
  assert.equal(supportedLanguages().size, 18);

  // Missing package error for tree-sitter-only language.
  assert.throws(
    () => parseFile("main.go", "package main\nfunc main() {}\n"),
    (err: unknown) => err instanceof CodeParseError && err.code === "missing_package",
  );

  const root = await mkdtemp(path.join(os.tmpdir(), "tm-code-"));
  try {
    await writeFile(
      path.join(root, "core.ts"),
      "export function dbQuery(sql: string) {\n  return sql;\n}\nexport function unusedHelper() {\n  return 1;\n}\n",
      "utf8",
    );
    await writeFile(
      path.join(root, "service.ts"),
      'import { dbQuery } from "./core.ts";\nexport function loadUser(id: number) {\n  return dbQuery(String(id));\n}\n',
      "utf8",
    );
    await writeFile(
      path.join(root, "api.ts"),
      'import { loadUser } from "./service.ts";\nexport function getUser() {\n  return loadUser(1);\n}\napp.get("/users", getUser);\n',
      "utf8",
    );

    const graph = await indexCode(root);
    assert.equal(graph.files.size, 3);
    assert.equal(graph.endpoints.length, 1);

    const down = await codeImpact(graph, "getUser", { direction: "downstream", maxDepth: 3 });
    assert.equal(down.engine, "sdk");
    const downNames = new Set(down.impacted.map((i) => i.name));
    assert.ok(downNames.has("loadUser"));
    assert.ok(downNames.has("dbQuery"));

    const up = await codeImpact(graph, "dbQuery", { direction: "upstream", maxDepth: 3 });
    const upNames = new Set(up.impacted.map((i) => i.name));
    assert.ok(upNames.has("loadUser"));
    assert.ok(upNames.has("getUser"));

    const unused = new Set(codeUnused(graph).map((s) => s.name));
    assert.ok(unused.has("unusedHelper"));
    assert.ok(!unused.has("getUser"));

    const eps = codeEndpoints(graph, { method: "GET", pathPrefix: "/u" });
    assert.equal(eps.length, 1);
    assert.equal(eps[0].path, "/users");

    // GSQL runner success path.
    const viaGsql = await codeImpact(graph, "getUser", {
      gsqlRunner: async (name) => {
        assert.equal(name, "tm_impact");
        return {
          impacted: [
            {
              node_id: "sym:core.ts::dbQuery",
              label: "CodeSymbol",
              depth: 2,
              via_edge_type: "CALLS",
              via_from: "sym:service.ts::loadUser",
            },
          ],
        };
      },
    });
    assert.equal(viaGsql.engine, "gsql");
    assert.equal(viaGsql.impacted.length, 1);

    // GSQL runner error triggers automatic SDK fallback.
    const fallback = await codeImpact(graph, "getUser", {
      gsqlRunner: async () => {
        throw new Error("tm_impact not installed");
      },
    });
    assert.equal(fallback.engine, "sdk");
    assert.match(fallback.fallbackReason ?? "", /not installed/);

    // SCIP JSON loader & protobuf missing_package error.
    const scipPath = path.join(root, "scip.json");
    await writeFile(
      scipPath,
      JSON.stringify({
        metadata: { tool_info: { name: "scip-typescript", version: "0.3" } },
        documents: [
          {
            relative_path: "a.ts",
            language: "typescript",
            symbols: [{ symbol: "scip-ts npm pkg 1.0 a.ts/Foo#", kind: 7 }],
            occurrences: [
              { symbol: "scip-ts npm pkg 1.0 a.ts/Foo#", range: [0, 0, 3], symbol_roles: 1 },
            ],
          },
          {
            relative_path: "b.ts",
            language: "typescript",
            occurrences: [
              { symbol: "scip-ts npm pkg 1.0 a.ts/Foo#", range: [2, 0, 3], symbol_roles: 8 },
            ],
          },
        ],
      }),
      "utf8",
    );
    const scip = await loadScipJson(scipPath);
    assert.equal(scip.symbolCount, 1);
    assert.equal(scip.files.get("b.ts")?.edges[0]?.toId, "sym:a.ts::Foo");
    assert.equal((await loadScipIndex(scipPath)).symbolCount, 1);

    await assert.rejects(
      () => loadScipProtobuf(path.join(root, "index.scip")),
      (err: unknown) => err instanceof CodeParseError && err.code === "missing_package",
    );
  } finally {
    await rm(root, { recursive: true, force: true });
  }
});

test("code: atCommit reads historical git snapshot", async () => {
  const root = await mkdtemp(path.join(os.tmpdir(), "tm-git-"));
  try {
    execFileSync("git", ["init", root]);
    execFileSync("git", ["-C", root, "config", "user.email", "test@tigermem.dev"]);
    execFileSync("git", ["-C", root, "config", "user.name", "TigerMem Test"]);

    await writeFile(path.join(root, "mod.ts"), "export function v1Func() { return 1; }\n", "utf8");
    execFileSync("git", ["-C", root, "add", "."]);
    execFileSync("git", ["-C", root, "commit", "-m", "v1"]);
    const c1 = execFileSync("git", ["-C", root, "rev-parse", "HEAD"], { encoding: "utf8" }).trim();

    await writeFile(path.join(root, "mod.ts"), "export function v2Func() { return 2; }\n", "utf8");
    execFileSync("git", ["-C", root, "add", "."]);
    execFileSync("git", ["-C", root, "commit", "-m", "v2"]);

    const g1 = await atCommit(root, c1);
    const g2 = await atCommit(root, "HEAD");
    assert.deepEqual(
      Array.from(g1.symbols.values()).map((s) => s.name),
      ["v1Func"],
    );
    assert.deepEqual(
      Array.from(g2.symbols.values()).map((s) => s.name),
      ["v2Func"],
    );
  } finally {
    await rm(root, { recursive: true, force: true });
  }
});
