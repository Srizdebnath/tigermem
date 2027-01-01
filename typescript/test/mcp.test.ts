import assert from "node:assert/strict";
import { spawnSync } from "node:child_process";
import * as path from "node:path";
import { describe, it } from "node:test";
import { MCPServer, MCP_PROTOCOL_VERSION, assertReadOnlyCypher } from "../src/mcp.js";
import { READ_TOOLS, WRITE_TOOLS } from "../src/mcpSpec.js";

class TestError extends Error {
  readonly code: string;
  readonly field: string | null;
  readonly retryable = false;
  constructor(message: string, code: string, field: string | null = null) {
    super(message);
    this.name = "TestError";
    this.code = code;
    this.field = field;
  }
}

type ToolResultShape = {
  protocolVersion: string;
  tools: unknown[];
  isError: boolean;
  structuredContent: {
    code: string;
    hint: unknown;
    count: number;
    record: { name: string };
  };
};

function resultOf(response: Record<string, unknown> | null): ToolResultShape {
  return (response?.result ?? {}) as ToolResultShape;
}

function makeStubClient() {
  return {
    entities: {
      get: async (id: string) => {
        if (id === "missing") throw new TestError(`Missing ${id}`, "not_found", "id");
        return { record: { id, type: "Person", name: "Ada" } };
      },
      create: async (args: Record<string, unknown>) => ({
        record: {
          id: `${String(args.type).toLowerCase()}:${String(args.name).toLowerCase()}`,
          ...args,
        },
      }),
    },
    runCypher: async (args: Record<string, unknown>) => ({
      rows: [args],
      count: 1,
      truncated: false,
    }),
  };
}

describe("Cypher guard", () => {
  it("allows read-only queries and ignores string literals/comments", () => {
    assert.doesNotThrow(() => assertReadOnlyCypher("MATCH (n:TMNode) RETURN n LIMIT 5"));
    assert.doesNotThrow(() =>
      assertReadOnlyCypher("MATCH (n) WHERE n.doc = 'DELETE' // CREATE\nRETURN n"),
    );
  });

  it("rejects mutating clauses", () => {
    for (const q of [
      "CREATE (n:X)",
      "MATCH (n) DETACH DELETE n",
      "MATCH (n) SET n.a = 1",
      "MERGE (n:X)",
    ]) {
      assert.throws(() => assertReadOnlyCypher(q), /Read-only query guard/);
    }
  });
});

describe("MCPServer", () => {
  it("exposes read tools by default and gates write tools behind includeWrite", async () => {
    const readServer = new MCPServer({ client: makeStubClient(), includeWrite: false });
    const writeServer = new MCPServer({ client: makeStubClient(), includeWrite: true });

    const init = await readServer.handleMessage({ jsonrpc: "2.0", id: 1, method: "initialize" });
    assert.equal(resultOf(init).protocolVersion, MCP_PROTOCOL_VERSION);

    const rlist = await readServer.handleMessage({ jsonrpc: "2.0", id: 2, method: "tools/list" });
    assert.equal(resultOf(rlist).tools.length, READ_TOOLS.length);

    const wlist = await writeServer.handleMessage({ jsonrpc: "2.0", id: 3, method: "tools/list" });
    assert.equal(resultOf(wlist).tools.length, READ_TOOLS.length + WRITE_TOOLS.length);

    const denied = await readServer.handleMessage({
      jsonrpc: "2.0",
      id: 4,
      method: "tools/call",
      params: { name: "create_entity", arguments: { type: "Person", name: "Ada" } },
    });
    assert.equal(resultOf(denied).isError, true);
    assert.equal(resultOf(denied).structuredContent.code, "write_disabled");

    const ok = await writeServer.handleMessage({
      jsonrpc: "2.0",
      id: 5,
      method: "tools/call",
      params: { name: "create_entity", arguments: { type: "Person", name: "Ada" } },
    });
    assert.equal(resultOf(ok).isError, false);
    assert.equal(resultOf(ok).structuredContent.record.name, "Ada");
  });

  it("deduplicates ToolError hints once per session and guards run_cypher", async () => {
    const server = new MCPServer({ client: makeStubClient(), includeWrite: false });

    const err1 = await server.handleMessage({
      jsonrpc: "2.0",
      id: 1,
      method: "tools/call",
      params: { name: "get_entity", arguments: { id: "missing" } },
    });
    const err2 = await server.handleMessage({
      jsonrpc: "2.0",
      id: 2,
      method: "tools/call",
      params: { name: "get_entity", arguments: { id: "missing" } },
    });
    assert.equal(resultOf(err1).structuredContent.code, "not_found");
    assert.ok(resultOf(err1).structuredContent.hint);
    assert.equal(resultOf(err2).structuredContent.hint, null);

    const blocked = await server.handleMessage({
      jsonrpc: "2.0",
      id: 3,
      method: "tools/call",
      params: { name: "run_cypher", arguments: { query: "MATCH (n) DELETE n" } },
    });
    assert.equal(resultOf(blocked).structuredContent.code, "read_only_query");

    const allowed = await server.handleMessage({
      jsonrpc: "2.0",
      id: 4,
      method: "tools/call",
      params: { name: "run_cypher", arguments: { query: "MATCH (n) RETURN n" } },
    });
    assert.equal(resultOf(allowed).isError, false);
    assert.equal(resultOf(allowed).structuredContent.count, 1);
  });

  it("speaks real JSON-RPC 2.0 over stdio subprocess", () => {
    const cliPath = path.resolve(import.meta.dirname, "../src/cli.ts");
    const requests = [
      { jsonrpc: "2.0", id: 1, method: "initialize" },
      { jsonrpc: "2.0", method: "notifications/initialized" },
      { jsonrpc: "2.0", id: 2, method: "tools/list" },
      {
        jsonrpc: "2.0",
        id: 3,
        method: "tools/call",
        params: { name: "run_cypher", arguments: { query: "CREATE (n:X)" } },
      },
      {
        jsonrpc: "2.0",
        id: 4,
        method: "tools/call",
        params: { name: "create_entity", arguments: { type: "Person", name: "Ada" } },
      },
    ];
    const res = spawnSync(process.execPath, ["--import", "tsx", cliPath, "mcp"], {
      input: `${requests.map((r) => JSON.stringify(r)).join("\n")}\n`,
      encoding: "utf8",
      timeout: 15000,
    });
    assert.equal(res.status, 0, res.stderr);
    const replies = res.stdout
      .trim()
      .split("\n")
      .map((line) => JSON.parse(line));
    assert.equal(replies.length, 4);
    assert.equal(replies[0].result.serverInfo.name, "tigermem");
    assert.equal(replies[1].result.tools.length, READ_TOOLS.length);
    assert.equal(replies[2].result.structuredContent.code, "read_only_query");
    assert.equal(replies[3].result.structuredContent.code, "write_disabled");
  });
});
