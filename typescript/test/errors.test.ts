import assert from "node:assert/strict";
import { describe, it } from "node:test";
import {
  ConflictError,
  ExtractionError,
  HINTS,
  InternalError,
  NotFoundError,
  PromptTemplateError,
  STORE_CLOSED_MESSAGE,
  SetupError,
  StoreError,
  TigerMemError,
  TransientError,
  ValidationError,
  WARNING_HINTS,
  escapeControls,
  maskUri,
  mcpWarningHints,
  redactSecret,
  redactUri,
  redactUrls,
  requireEncodedUserinfo,
  storedDataError,
} from "../src/errors.js";

describe("errors", () => {
  it("provides non-empty hints for every error and warning code", () => {
    for (const [code, hint] of Object.entries(HINTS)) {
      assert.equal(typeof hint, "string");
      assert.ok(hint.length > 10, `empty hint for ${code}`);
    }
    for (const [code, hint] of Object.entries(WARNING_HINTS)) {
      assert.equal(typeof hint, "string");
      assert.ok(hint.length > 10, `empty warning hint for ${code}`);
    }
  });

  it("tailors MCP warning hints by tool profile", () => {
    const writeHints = mcpWarningHints("write");
    const coreHints = mcpWarningHints("core");
    assert.ok(writeHints.basic_extraction.includes("insert_text"));
    assert.ok(coreHints.contradiction.includes("--tools write"));
    assert.ok(!writeHints.contradiction.includes("--tools write"));
  });

  it("has TigerMem store closed message", () => {
    assert.ok(STORE_CLOSED_MESSAGE.includes("closed"));
    assert.ok(STORE_CLOSED_MESSAGE.includes("TigerMem"));
  });

  it("serializes error hierarchy with hints and retryable flag", () => {
    const err = new TigerMemError("bad value", { code: "invalid_argument", field: "depth" });
    const data = err.toDict();
    assert.equal(data.error, "bad value");
    assert.equal(data.error_type, "TigerMemError");
    assert.equal(data.code, "invalid_argument");
    assert.equal(data.field, "depth");
    assert.equal(data.hint, HINTS.invalid_argument);
    assert.equal(data.retryable, false);
    assert.ok(String(data.docs).endsWith("#invalid_argument"));

    const trans = new TransientError("busy");
    assert.equal(trans.retryable, true);
    assert.ok(trans instanceof StoreError);

    const rl = new ExtractionError("rate limited", { code: "llm_rate_limited" });
    assert.equal(rl.retryable, true);

    const nf = new NotFoundError("Entity", "person:ada", undefined, {
      namespace: "demo",
      suggestion: "person:adam",
    });
    assert.equal(nf.code, "not_found");
    assert.ok(nf.message.includes("person:ada"));
    assert.ok(nf.message.includes("demo"));
    assert.ok(nf.message.includes("person:adam"));

    assert.equal(new ConflictError("Entity", "person:ada").code, "already_exists");
    assert.ok(new SetupError("missing") instanceof TigerMemError);
    assert.ok(new PromptTemplateError("bad") instanceof TigerMemError);
    assert.ok(new InternalError("boom") instanceof TigerMemError);
  });

  it("includes violations on ValidationError", () => {
    const err = new ValidationError("strict failure", {
      code: "schema_violation",
      violations: [
        { code: "unknown_entity_type", message: "Widget not in schema", target_type: "Widget" },
      ],
    });
    const dict = err.toDict() as { violations: Array<{ code: string }> };
    assert.equal(dict.violations.length, 1);
    assert.equal(dict.violations[0].code, "unknown_entity_type");
  });

  it("builds storedDataError cleanly", () => {
    const err = storedDataError({ id: "entity:1", ns: "acme" }, "doc", "a JSON object");
    assert.equal(err.code, "invalid_stored_data");
    assert.equal(err.field, "doc");
    assert.ok(err.message.includes("entity:1"));
    assert.ok(err.message.includes("acme"));
  });

  it("redacts URI userinfo, query tokens, bearer headers, and explicit secrets", () => {
    const uri = "https://alice:s3cr3t@example.tgcloud.io:443/restpp?token=tok_123&mode=read";
    const masked = maskUri(uri);
    assert.ok(!masked.includes("s3cr3t"));
    assert.ok(!masked.includes("tok_123"));
    assert.ok(masked.includes("***"));
    assert.ok(masked.includes("mode=read"));

    const msg = `failed calling ${uri} with Authorization: Bearer eyJhbGciOiJIUzI1NiJ9.abc`;
    const cleaned = redactSecret(msg, "raw-secret-val");
    assert.ok(!cleaned.includes("s3cr3t"));
    assert.ok(!cleaned.includes("tok_123"));
    assert.ok(!cleaned.includes("eyJhbGciOiJIUzI1NiJ9.abc"));
    assert.ok(cleaned.includes("Bearer ***"));

    assert.ok(!redactUri(`uri=${JSON.stringify(uri)}`, uri).includes("s3cr3t"));
    assert.ok(!redactUrls(`url is ${uri}`).includes("tok_123"));
    assert.equal(redactSecret("token=my_tg_tok", "my_tg_tok"), "token=***");
  });

  it("validates encoded userinfo", () => {
    assert.doesNotThrow(() =>
      requireEncodedUserinfo("https://user:p%40ss@host.example.com:443/graph"),
    );
    assert.throws(
      () => requireEncodedUserinfo("https://user:p@ss@host.example.com:443/graph"),
      (err: unknown) => err instanceof ValidationError && err.code === "invalid_setting",
    );
  });

  it("escapes control characters", () => {
    assert.equal(escapeControls("a\nb\tc\x00\x1b"), "a\\nb\\tc\\x00\\x1b");
  });
});
