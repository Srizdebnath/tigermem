import assert from "node:assert/strict";
import { describe, it } from "node:test";
import { ValidationError } from "../src/errors.ts";
import {
  MAX_ID_BYTES,
  MAX_JSON_DEPTH,
  RESERVED_ID_PREFIXES,
  canonicalEntityId,
  chunkId,
  cleanName,
  contentHash,
  decisionId,
  embeddingId,
  embeddingKey,
  entityId,
  entityMergeId,
  evidenceId,
  foldName,
  hashParts,
  mergeEntryId,
  namespaceProblem,
  normalizeRelType,
  normalizeSourceText,
  normalizeText,
  preferenceId,
  profileId,
  quoteLabel,
  rejectProtoKeys,
  relationId,
  requireCleanJson,
  requireIdentifier,
  requireJsonDepth,
  requireNamespace,
  slug,
  sourceNodeId,
  sourceVersionId,
  stepId,
  textVersionId,
  tombstoneId,
  traceOfStep,
} from "../src/ids.ts";

describe("ids", () => {
  it("normalizes unicode and source text", () => {
    assert.equal(normalizeText("Cafe\u0301"), "Café");
    assert.equal(cleanName("  \u200bHello\ufeff World  "), "Hello World");
    assert.equal(normalizeSourceText("\ufeffline1\r\nline2\rline3"), "line1\nline2\nline3");
    assert.equal(foldName("İSTANBUL"), "istanbul");
    assert.equal(slug("  Hello   World  "), "hello-world");
  });

  it("canonicalizes org suffixes and symbol spellings in entityId", () => {
    assert.equal(entityId("Company", "The Acme Corp."), "company:acme");
    assert.equal(entityId("organization", "Acme, Inc."), "organization:acme");
    assert.equal(entityId("company", "Ferrari S.p.A."), "company:ferrari");
    assert.equal(entityId("company", "Day Spa"), "company:day-spa");
    assert.equal(entityId("company", "O'Reilly Media LLC"), "company:oreilly-media");
    assert.equal(entityId("company", "Beta S.A."), "company:beta");
    assert.equal(entityId("language", "C++"), "language:c-plus-plus");
    assert.equal(entityId("language", "C#"), "language:c-sharp");
    assert.equal(entityId("language", "C"), "language:c");
    assert.equal(entityId("framework", ".NET"), "framework:dot-net");
    assert.equal(entityId("framework", "NET"), "framework:net");
    assert.throws(() => entityId("foo:bar", "baz"), ValidationError);
  });

  it("canonicalizes explicit entity ids and relation types", () => {
    assert.equal(canonicalEntityId("Person:Ada Lovelace"), "person:ada-lovelace");
    assert.throws(() => canonicalEntityId("nocolon"), ValidationError);
    assert.throws(() => canonicalEntityId(":noname"), ValidationError);

    assert.equal(normalizeRelType("worksAt"), "WORKS_AT");
    assert.equal(normalizeRelType("works at"), "WORKS_AT");
    assert.equal(normalizeRelType("v2Api"), "V2_API");
    assert.throws(() => normalizeRelType("!!!"), ValidationError);
  });

  it("computes deterministic collision-free blake2b-96 derived ids", () => {
    const h1 = hashParts("a", "bc");
    const h2 = hashParts("ab", "c");
    const h3 = hashParts(null, "");
    const h4 = hashParts("", "");
    assert.equal(h1.length, 24);
    assert.notEqual(h1, h2);
    assert.notEqual(h3, h4);

    assert.equal(contentHash(new TextEncoder().encode("hello")).length, 24);
    const rid = relationId("person:ada", "builtWith", "tool:tigermem");
    assert.ok(rid.startsWith("relation:") && rid.split(":")[1].length === 24);
    assert.equal(rid, relationId("Person:Ada", "BUILT_WITH", "Tool:TigerMem"));

    const pid = preferenceId("person:ada", "preference", "Editor", "tool:vim");
    assert.ok(pid.startsWith("preference:"));
    assert.equal(pid, preferenceId("person:ada", "preference", "editor", "tool:vim"));

    const did = decisionId("person:ada", "Use TigerGraph");
    assert.ok(did.startsWith("decision:"));
    assert.notEqual(decisionId(null, "Use TigerGraph"), did);

    assert.equal(profileId("Person:Ada"), "profile:person:ada");
    assert.equal(sourceNodeId("doc-1"), "source:doc-1");
    const sv = sourceVersionId("doc-1", "abc");
    assert.ok(sv.startsWith("sv:"));
    assert.notEqual(textVersionId("doc-1", "hello"), textVersionId("doc-1", "hello", [512, 64]));
    assert.equal(chunkId(sv, 3), `${sv}:chunk:3`);
    assert.ok(evidenceId("e:1", "doc-1", sv, null, "quote", 0, 5).startsWith("evidence:"));
    assert.ok(entityMergeId("a:1", "a:2").startsWith("entitymerge:"));
    assert.ok(tombstoneId("entity", "a:1", "2027-01-01T00:00:00Z").startsWith("tombstone:"));
    assert.equal(embeddingId("person:ada"), "entityembedding:person:ada");
    assert.equal(embeddingKey("model-x", "hello").length, 24);
    assert.equal(mergeEntryId("m1", "rewrite", 0), "m1:rewrite:0");
    const sid = stepId("decision:abc", 2);
    assert.equal(sid, "decisionstep:decision:abc:step:2");
    assert.equal(traceOfStep(sid), "decision:abc");
    assert.ok(RESERVED_ID_PREFIXES.has("relation"));
  });

  it("enforces JSON hygiene and namespace guards", () => {
    const withProto = JSON.parse('{"nested":[{"__proto__":{}}]}');
    assert.throws(() => rejectProtoKeys(withProto), ValidationError);

    let deep: unknown = 1;
    for (let i = 0; i < MAX_JSON_DEPTH + 2; i += 1) {
      deep = { a: deep };
    }
    assert.throws(() => requireJsonDepth("props", deep), ValidationError);

    assert.doesNotThrow(() => requireCleanJson("props", { ok: [1, true, null, "text"] }));
    assert.throws(() => requireCleanJson("props", { bad: Number.NaN }), ValidationError);
    assert.throws(() => requireCleanJson("props", { big: 2 ** 53 + 2 }), ValidationError);
    assert.throws(() => requireCleanJson("props", { nul: "a\x00b" }), ValidationError);

    assert.doesNotThrow(() => requireNamespace("acme-prod"));
    assert.equal(namespaceProblem("acme-prod"), null);
    assert.notEqual(namespaceProblem("Cafe\u0301"), null);
    assert.notEqual(namespaceProblem("a\u200bb"), null);
    assert.notEqual(namespaceProblem("x".repeat(MAX_ID_BYTES + 1)), null);

    assert.equal(quoteLabel("Simple_Name"), "Simple_Name");
    assert.equal(quoteLabel("has `tick`"), "`has ``tick```");
    assert.equal(requireIdentifier("ok_1"), "ok_1");
    assert.throws(() => requireIdentifier("bad-key"), ValidationError);
  });
});
