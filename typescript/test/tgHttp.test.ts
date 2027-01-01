import assert from "node:assert/strict";
import { describe, it } from "node:test";
import { StoreError } from "../src/stores/docRows.js";
import { TigerGraphHTTPClient } from "../src/stores/tgHttp.js";

function mockClient(
  handler: (url: URL) => { status: number; body: unknown },
): TigerGraphHTTPClient {
  const client = new TigerGraphHTTPClient({
    host: "https://example.test",
    graph: "tg",
    token: "tkn",
    maxRetries: 0,
    timeoutMs: 1000,
  });
  // @ts-expect-error override private for unit test
  client.requestJson = async (_method: string, path: string) => {
    const res = handler(new URL(`https://example.test${path}`));
    if (res.status >= 400) {
      // Simulate classifyHttpError behavior for the cases we care about.
      const text = JSON.stringify(res.body);
      const err = new StoreError(
        `TigerGraph request failed (HTTP ${res.status}) on ${path}: ${text}`,
        {
          code: res.status === 404 ? "database_not_found" : "query_failed",
        },
      );
      // For Savanna 400-style "not a valid vertex id" the real client classifies as query_failed.
      if (res.status === 400) {
        throw new StoreError(`TigerGraph request failed (HTTP 400) on ${path}: ${text}`, {
          code: "query_failed",
        });
      }
      throw err;
    }
    return res.body as Record<string, unknown>;
  };
  return client;
}

describe("TigerGraphHTTPClient.getVertex missing-id handling", () => {
  it("returns null for Savanna 'not a valid vertex id' query_failed error", async () => {
    const client = new TigerGraphHTTPClient({
      host: "https://example.test",
      graph: "tg",
      token: "tkn",
      maxRetries: 0,
    });
    // Stub requestJson to throw the exact Savanna-shaped error.
    // @ts-expect-error test override
    client.requestJson = async () => {
      throw new StoreError(
        "TigerGraph request failed (HTTP 400) on /restpp/graph/tg/vertices/TMNode/x: The input vertex id 'x' is not a valid vertex id for vertex type = TMNode.",
        { code: "query_failed" },
      );
    };
    const res = await client.getVertex("TMNode", "x");
    assert.equal(res, null);
  });

  it("returns null for database_not_found / does not exist", async () => {
    const client = new TigerGraphHTTPClient({
      host: "https://example.test",
      graph: "tg",
      token: "tkn",
      maxRetries: 0,
    });
    // @ts-expect-error test override
    client.requestJson = async () => {
      throw new StoreError("Vertex does not exist (rest-3002)", { code: "database_not_found" });
    };
    const res = await client.getVertex("TMNode", "missing");
    assert.equal(res, null);
  });

  it("propagates genuine auth/query errors", async () => {
    const client = new TigerGraphHTTPClient({
      host: "https://example.test",
      graph: "tg",
      token: "tkn",
      maxRetries: 0,
    });
    // @ts-expect-error test override
    client.requestJson = async () => {
      throw new StoreError("Authentication failed", { code: "store_auth_failed" });
    };
    await assert.rejects(
      () => client.getVertex("TMNode", "x"),
      (err: unknown) => {
        assert(err instanceof StoreError);
        assert.equal(err.code, "store_auth_failed");
        return true;
      },
    );
  });
});

describe("TigerGraphHTTPClient.getEdgesFrom missing-id handling", () => {
  it("returns [] for Savanna 'not a valid vertex id' on edge read", async () => {
    const client = new TigerGraphHTTPClient({
      host: "https://example.test",
      graph: "tg",
      token: "tkn",
      maxRetries: 0,
    });
    // @ts-expect-error test override
    client.requestJson = async () => {
      throw new StoreError(
        "The input vertex id 'x' is not a valid vertex id for vertex type = TMNode.",
        { code: "query_failed" },
      );
    };
    const res = await client.getEdgesFrom("TMNode", "x");
    assert.deepEqual(res, []);
  });

  it("propagates genuine edge query errors", async () => {
    const client = new TigerGraphHTTPClient({
      host: "https://example.test",
      graph: "tg",
      token: "tkn",
      maxRetries: 0,
    });
    // @ts-expect-error test override
    client.requestJson = async () => {
      throw new StoreError("Graph not running", { code: "query_failed" });
    };
    await assert.rejects(() => client.getEdgesFrom("TMNode", "x"), /Graph not running/);
  });
});
