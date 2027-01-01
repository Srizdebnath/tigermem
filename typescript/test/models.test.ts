import assert from "node:assert/strict";
import * as fs from "node:fs";
import * as path from "node:path";
import { describe, it } from "node:test";
import { VERSION } from "../src/index.js";
import {
  type Entity,
  type InsertResult,
  LLM_CONCURRENCY,
  LLM_MAX_RETRIES,
  LLM_MAX_TOKENS,
  LLM_TIMEOUT,
  type Preference,
  type Relation,
  type RetrievalResult,
} from "../src/models.js";
import { STORE_METHODS } from "../src/protocols.js";

describe("models & protocols", () => {
  it("exports version and LLM defaults", () => {
    const pkg = JSON.parse(
      fs.readFileSync(path.resolve(import.meta.dirname, "../package.json"), "utf8"),
    ) as { version: string };
    assert.equal(VERSION, pkg.version);
    assert.equal(LLM_TIMEOUT, 120.0);
    assert.equal(LLM_CONCURRENCY, 4);
    assert.equal(LLM_MAX_TOKENS, 8192);
    assert.equal(LLM_MAX_RETRIES, 3);
  });

  it("supports typed core domain and result objects", () => {
    const entity: Entity = {
      id: "person:ada",
      type: "person",
      name: "Ada",
      aliases: ["Augusta"],
      external_ids: {},
      properties: {},
      placeholder: false,
      relevance: 1.0,
      source_ids: [],
    };
    const relation: Relation = {
      id: "relation:1",
      from_entity: entity.id,
      type: "BUILT",
      to_entity: "tool:tigermem",
      properties: {},
      evidence: [],
      revision: 1,
      is_current: true,
      relevance: 1.0,
    };
    const pref: Preference = {
      id: "preference:1",
      subject_entity: entity.id,
      stance: "preference",
      key: "db",
      value_entity: "tool:tigermem",
      strength: 1.0,
      properties: {},
      evidence: [],
      revision: 1,
      is_current: true,
    };
    const insertRes: InsertResult = {
      source_id: "s1",
      source_version: "sv:1",
      outcome: "created",
      entities_created: 1,
      entities_updated: 0,
      relations_created: 1,
      relations_updated: 0,
      preferences_created: 1,
      decisions_created: 0,
      evidence_created: 0,
      warnings: [],
      tiers: { extraction: "regex" },
      held: [],
    };
    const retrievalRes: RetrievalResult = {
      query: "who built it?",
      context: "GRAPH | Ada BUILT TigerMem",
      records: [],
      seeds: [],
      conflicts: [],
      tiers: { seeds: "bm25", traversal: "bfs", rerank: "off" },
      token_estimate: 10,
      truncated: false,
    };
    assert.equal(relation.from_entity, "person:ada");
    assert.equal(pref.stance, "preference");
    assert.equal(insertRes.outcome, "created");
    assert.equal(retrievalRes.truncated, false);
  });

  it("lists all 24 GraphPrimitives plus initialize and transaction", () => {
    assert.equal(STORE_METHODS.length, 26);
    assert.ok(STORE_METHODS.includes("run_cypher"));
    assert.ok(STORE_METHODS.includes("count_edge_versions_in_ns"));
    assert.ok(STORE_METHODS.includes("delete_edges_touching_by_type"));
    assert.ok(STORE_METHODS.includes("initialize"));
    assert.ok(STORE_METHODS.includes("transaction"));
  });
});
