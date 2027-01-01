import assert from "node:assert/strict";
import { describe, it } from "node:test";
import { assertReadOnlyCypher, isReadOnlyCypher } from "../src/cypherGuard.js";
import { ConflictError, ValidationError } from "../src/errors.js";
import {
  Schema,
  checkSchemaVersion,
  draftSchemaFromTables,
  loadSchema,
  saveSchema,
} from "../src/schema.js";
import { TermIndex, normalizeTerm, similarity } from "../src/terms.js";

function sampleSchema(mode: "off" | "warn" | "strict" = "warn", version = 1): Schema {
  return new Schema({
    version,
    name: "org-ontology",
    mode,
    allow_unknown_types: false,
    entity_types: {
      Person: {
        name: "Person",
        definition: "A human being.",
        aliases: ["Human", "Individual"],
        synonyms: ["Employee", "Staff Member"],
        mappings: { schema_org: "https://schema.org/Person" },
        certified: true,
        allow_extra_properties: false,
        properties: {
          age: { name: "age", type: "int", min_value: 0, max_value: 150 },
          role: { name: "role", type: "string", required: true, enum: ["eng", "pm", "exec"] },
        },
      },
      Company: {
        name: "Company",
        aliases: ["Org", "Organization"],
        synonyms: ["Firm", "Employer"],
        properties: { founded: { name: "founded", type: "date" } },
      },
    },
    relation_types: {
      WORKS_AT: {
        name: "WORKS_AT",
        from_types: ["Person"],
        to_types: ["Company"],
        aliases: ["EMPLOYED_BY"],
        synonyms: ["works for", "joined"],
        max_count: 1,
        certified: true,
      },
    },
  });
}

describe("cypherGuard", () => {
  it("allows read-only queries and ignores keywords inside strings/comments/backticks", () => {
    const allowed = [
      "MATCH (n) RETURN n LIMIT 10",
      "MATCH (n) WHERE n.note = 'DELETE FROM users; DROP TABLE x' RETURN n",
      "MATCH (n) WHERE n.`create` = 1 RETURN n",
      "// CREATE (x:Foo)\nMATCH (n) RETURN n",
      "/* MERGE (a)-[:R]->(b) */\nMATCH (n) RETURN n",
      "CALL db.labels() YIELD label RETURN label",
      "CALL { MATCH (n) RETURN n LIMIT 5 } RETURN n",
    ];
    for (const q of allowed) {
      assert.equal(isReadOnlyCypher(q), true, q);
      assert.equal(assertReadOnlyCypher(q), q.trim());
    }
  });

  it("rejects mutating clauses, multi-statement injections, and write procedures", () => {
    const blocked = [
      "CREATE (n:Person)",
      "MERGE (a)-[:R]->(b)",
      "MATCH (n) DETACH DELETE n",
      "MATCH (n) SET n.a = 1",
      "MATCH (n) REMOVE n.a",
      "DROP INDEX foo",
      "MATCH (n) RETURN n; DELETE n",
      "CALL { MATCH (n) DELETE n } RETURN 1",
      "CALL apoc.create.node(['Person'], {})",
      "CALL db.createLabel('X')",
      "",
    ];
    for (const q of blocked) {
      assert.equal(isReadOnlyCypher(q), false, q);
      assert.throws(
        () => assertReadOnlyCypher(q),
        (err: unknown) => err instanceof ValidationError && err.code === "read_only_query",
      );
    }
  });
});

describe("terms", () => {
  it("normalizes and expands ontology terms preserving symbols", () => {
    assert.equal(normalizeTerm("  Staff_Member / Lead "), "staff member lead");
    const idx = new TermIndex([
      { canonical: "Person", kind: "entity_type", aliases: ["Human"], synonyms: ["Staff Member"] },
      { canonical: "Language", kind: "entity_type", synonyms: ["C++", ".NET"] },
    ]);
    const hits = idx.lookup("staff-member");
    assert.equal(hits.length, 1);
    assert.equal(hits[0]?.canonical, "Person");
    assert.equal(hits[0]?.matchKind, "synonym");

    const expanded = idx.expandQuery("Which staff member uses C++ and .NET?");
    const canons = expanded.map((m) => m.canonical);
    assert.ok(canons.includes("Person"));
    assert.ok(canons.includes("Language"));
    assert.ok(similarity("TigerGraph", "Tiger Graph") > 0.8);
  });
});

describe("Schema", () => {
  it("rewrites aliases on write but never synonyms", () => {
    const s = sampleSchema();
    assert.equal(s.canonicalizeEntityType("Human"), "Person");
    assert.equal(s.canonicalizeEntityType("Employee"), "Employee");
    assert.equal(s.canonicalizeRelationType("EMPLOYED_BY"), "WORKS_AT");
    assert.equal(s.canonicalizeRelationType("works for"), "works for");

    const idx = s.termIndex();
    const hits = idx.lookup("Employee");
    assert.equal(hits[0]?.canonical, "Person");
    assert.equal(hits[0]?.matchKind, "synonym");
  });

  it("enforces off/warn/strict validation modes", () => {
    assert.deepEqual(sampleSchema("off").validateEntity("Unknown", { bad: 1 }), []);
    const warns = sampleSchema("warn").validateEntity("Person", { age: true, extra: 1 });
    const codes = new Set(warns.map((w) => w.code));
    assert.ok(codes.has("missing_required_property"));
    assert.ok(codes.has("invalid_property_type"));
    assert.ok(codes.has("unknown_property"));

    const strict = sampleSchema("strict");
    assert.throws(
      () => strict.validateEntity("Person", { role: "intern" }),
      (err: unknown) => err instanceof ValidationError && err.code === "schema_violation",
    );
    assert.throws(() => strict.validateRelation("WORKS_AT", "Company", "Person"));
    assert.deepEqual(strict.validateEntity("Human", { role: "eng", age: 30 }), []);
  });

  it("persists schema and rejects outdated versions", async () => {
    const nodes = new Map<string, Record<string, unknown>>();
    const store = {
      async getNode(ns: string, label: string, id: string) {
        return nodes.get(`${ns}\x1f${label}\x1f${id}`) ?? null;
      },
      async upsertNode(ns: string, label: string, id: string, props: Record<string, unknown>) {
        nodes.set(`${ns}\x1f${label}\x1f${id}`, { ...props });
      },
    };
    await saveSchema(store as never, "ns1", sampleSchema("warn", 2));
    const loaded = await loadSchema(store as never, "ns1");
    assert.equal(loaded?.version, 2);

    await assert.rejects(
      () => saveSchema(store as never, "ns1", sampleSchema("warn", 1)),
      (err: unknown) => err instanceof ConflictError && err.code === "schema_outdated",
    );
    checkSchemaVersion(2, 2);
    checkSchemaVersion(2, 3);
  });

  it("drafts schema from relational metadata only", () => {
    const s = draftSchemaFromTables(
      [
        {
          name: "users",
          columns: [
            { name: "id", type: "BIGINT", nullable: false, primary_key: true },
            { name: "active", type: "BOOLEAN", nullable: true },
          ],
        },
        {
          name: "orders",
          columns: [
            { name: "id", type: "INT", nullable: false, primary_key: true },
            { name: "user_id", type: "INT", nullable: false },
            { name: "total", type: "DECIMAL(10,2)", nullable: false },
          ],
          foreign_keys: [{ column: "user_id", ref_table: "users" }],
        },
        {
          name: "user_tags",
          columns: [
            { name: "user_id", type: "INT", nullable: false },
            { name: "tag_id", type: "INT", nullable: false },
          ],
          foreign_keys: [
            { column: "user_id", ref_table: "users" },
            { column: "tag_id", ref_table: "tags" },
          ],
        },
      ],
      { name: "shop" },
    );
    assert.ok("users" in s.entity_types);
    assert.ok(!("user_tags" in s.entity_types));
    assert.ok("USER_TAGS" in s.relation_types);
    assert.equal(s.relation_types.HAS_USERS?.max_count, 1);
    assert.equal(s.entity_types.orders?.properties?.total?.type, "float");
  });
});
