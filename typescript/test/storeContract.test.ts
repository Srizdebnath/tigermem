import assert from "node:assert/strict";
import { test } from "node:test";
import { StoreError, ValidationError, decodeDoc, encodeDoc } from "../src/stores/docRows.js";
import { SQLiteStore } from "../src/stores/sqlite.js";
import { normalizeBaseUrl, redactSecrets } from "../src/stores/tgHttp.js";
import { runStoreContract } from "../src/testing.js";

test("SQLiteStore passes full store contract suite", async () => {
  await runStoreContract(async () => {
    const store = new SQLiteStore(":memory:");
    await store.initialize();
    return store;
  });
});

test("docRows encodes deterministically and detects corruption", () => {
  const encoded = encodeDoc({ b: 2, a: 1 });
  assert.equal(encoded, '{"a":1,"b":2}');
  assert.deepEqual(decodeDoc(encoded), { a: 1, b: 2 });

  assert.throws(
    () => decodeDoc("{bad-json"),
    (err: unknown) => err instanceof StoreError && err.code === "store_error",
  );
  assert.throws(
    () => decodeDoc("[1,2,3]"),
    (err: unknown) => err instanceof StoreError && err.code === "store_error",
  );
  assert.throws(
    () => encodeDoc({ x: Number.NaN }),
    (err: unknown) => err instanceof ValidationError && err.code === "invalid_input",
  );
});

test("SQLiteStore enforces read-only cypher guard", async () => {
  const store = new SQLiteStore(":memory:");
  await store.initialize();
  try {
    await assert.rejects(
      () => store.runCypher("MATCH (n) DELETE n"),
      (err: unknown) => err instanceof ValidationError && err.code === "read_only_query",
    );
    await assert.rejects(
      () => store.runCypher("MATCH (n) RETURN n LIMIT 1"),
      (err: unknown) => err instanceof StoreError && err.code === "unsupported_operation",
    );
  } finally {
    await store.close();
  }
});

test("tgHttp URL validation and secret redaction", () => {
  assert.equal(normalizeBaseUrl("demo.tgcloud.io"), "https://demo.tgcloud.io");
  assert.throws(() => normalizeBaseUrl("http://demo.tgcloud.io"), ValidationError);
  assert.throws(() => normalizeBaseUrl("https://user:pass@demo.tgcloud.io"), ValidationError);

  const scrubbed = redactSecrets("Authorization: Bearer abcSECRET secret=xyz999 my_super_secret", [
    "my_super_secret",
  ]);
  assert.equal(scrubbed.includes("abcSECRET"), false);
  assert.equal(scrubbed.includes("xyz999"), false);
  assert.equal(scrubbed.includes("my_super_secret"), false);
  assert.equal(scrubbed.includes("[REDACTED]"), true);
});
