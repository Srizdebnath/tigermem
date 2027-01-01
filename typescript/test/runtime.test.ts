import assert from "node:assert/strict";
import { describe, it } from "node:test";
import {
  GraphSettings,
  type GraphSettingsOverrides,
  REDACTED,
  createStore,
  redactSecrets,
  registerStore,
  registeredStores,
  unregisterStore,
} from "../src/runtime.js";

describe("GraphSettings", () => {
  it("loads safe defaults", () => {
    const s = GraphSettings.fromEnv({});
    assert.equal(s.store, "sqlite");
    assert.equal(s.namespace, "default");
    assert.equal(s.level, "balanced");
    assert.equal(s.maxTier, null);
    assert.equal(s.schemaMode, "warn");
    assert.equal(s.tgPort, 443);
    assert.equal(s.tgVerifySsl, true);
    assert.equal(s.sqlitePath, ":memory:");
    assert.equal(s.mcpTools, "read");
  });

  it("auto-selects tigergraph from TIGERMEM_TG_* env vars", () => {
    const s = GraphSettings.fromEnv({
      TIGERMEM_TG_HOST: "https://example.tgcloud.io",
      TIGERMEM_TG_GRAPH: "MemoryGraph",
      TIGERMEM_TG_TOKEN: "tok-secret-123",
      TIGERMEM_TG_PORT: "8443",
      TIGERMEM_TG_VERIFY_SSL: "false",
      TIGERMEM_MCP_TOOLS: "write",
    });
    assert.equal(s.store, "tigergraph");
    assert.equal(s.tgPort, 8443);
    assert.equal(s.tgVerifySsl, false);
    assert.equal(s.mcpTools, "write");
    s.validateForStore();
  });

  it("redacts credentials from toString, toJSON, and redactSecrets", () => {
    const token = "tok_live_secret_abc";
    const secret = "sec_live_secret_xyz";
    const s = new GraphSettings({
      store: "tigergraph",
      tgHost: "https://example.tgcloud.io",
      tgGraph: "G",
      tgToken: token,
      tgSecret: secret,
    });
    assert.equal(s.toString().includes(token), false);
    assert.equal(s.toString().includes(secret), false);
    assert.equal(JSON.stringify(s).includes(token), false);
    assert.equal(s.toSafeObject().tgToken, REDACTED);
    assert.equal(s.toSafeObject().tgSecret, REDACTED);
    assert.equal(redactSecrets(`boom ${token}`, s), `boom ${REDACTED}`);
  });

  it("validates settings and overrides", () => {
    assert.throws(() => new GraphSettings({ store: "bogus" }));
    assert.throws(
      () => new GraphSettings({ level: "ultra" as unknown as GraphSettingsOverrides["level"] }),
    );
    assert.throws(() => new GraphSettings({ tgPort: 99999 }));
    assert.throws(() =>
      GraphSettings.fromEnv({}, { unknownKey: "x" } as unknown as GraphSettingsOverrides),
    );
    const partial = new GraphSettings({
      store: "tigergraph",
      tgHost: "https://example.tgcloud.io",
    });
    assert.throws(() => partial.validateForStore(), /TIGERMEM_TG_GRAPH/);
  });

  it("supports custom store factory registration", async () => {
    registerStore("custom_mem", (s) => ({ kind: "custom", ns: s.namespace }));
    try {
      assert.ok(registeredStores().includes("custom_mem"));
      const store = await createStore(new GraphSettings({ store: "custom_mem", namespace: "ns1" }));
      assert.deepEqual(store, { kind: "custom", ns: "ns1" });
    } finally {
      unregisterStore("custom_mem");
    }
  });
});
