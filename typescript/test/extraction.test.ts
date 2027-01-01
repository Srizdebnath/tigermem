import assert from "node:assert/strict";
import { describe, it } from "node:test";
import {
  RelationCertifiedError,
  type RelationRecord,
  handleContradiction,
} from "../src/contradiction.js";
import { chunkText, normalizeSourceText, verifyQuoteOffset } from "../src/extraction/chunking.js";
import { type LLMClient, extractWithLlm, mapLlmError } from "../src/extraction/llmExtractor.js";
import { extractDates, extractWithRegex } from "../src/extraction/regexExtractor.js";
import { type InsertBackend, InsertNamespace, resolveInsertTiers } from "../src/insert.js";
import {
  type EntityCandidate,
  ResolutionConflictError,
  canonicalName,
  levenshteinSimilarity,
  resolveEntities,
} from "../src/resolution.js";

class MemoryBackend implements InsertBackend {
  sourceVersions = new Map<string, string[]>();
  entities = new Map<string, Record<string, unknown>>();
  relations = new Map<string, Record<string, unknown>>();
  preferences = new Map<string, Record<string, unknown>>();
  decisions = new Map<string, Record<string, unknown>>();
  evidence: Array<Record<string, unknown>> = [];

  async hasSourceVersion(sourceId: string, sourceVersionId: string): Promise<boolean> {
    return this.sourceVersions.has(`${sourceId}|${sourceVersionId}`);
  }
  async listEntities(): Promise<EntityCandidate[]> {
    return [...this.entities.values()].map((e) => ({
      id: String(e.id),
      name: String(e.name),
      type: String(e.type),
      aliases: (e.aliases as string[] | undefined) ?? [],
      externalIds: (e.externalIds as Record<string, string> | undefined) ?? {},
    }));
  }
  async upsertEntity(record: Record<string, unknown>): Promise<string> {
    const id = String(record.id);
    this.entities.set(id, { ...record });
    return id;
  }
  async listCurrentRelations(): Promise<RelationRecord[]> {
    return [...this.relations.values()]
      .filter((r) => r.isCurrent !== false)
      .map((r) => ({
        id: String(r.id),
        fromId: String(r.fromId),
        type: String(r.type),
        toId: String(r.toId),
        eventTime: (r.eventTime as string | null | undefined) ?? null,
        isCurrent: true,
        certified: r.certified,
      }));
  }
  async upsertRelation(record: Record<string, unknown>): Promise<string> {
    const id = String(record.id);
    this.relations.set(id, { ...record });
    return id;
  }
  async retireRelation(
    relationId: string,
    opts: { validTo: string | null; invalidatedBy: string | null },
  ): Promise<void> {
    const r = this.relations.get(relationId);
    if (r) {
      r.isCurrent = false;
      r.validTo = opts.validTo;
      r.invalidatedBy = opts.invalidatedBy;
    }
  }
  async upsertPreference(record: Record<string, unknown>): Promise<string> {
    const id = String(record.id);
    this.preferences.set(id, { ...record });
    return id;
  }
  async upsertDecision(record: Record<string, unknown>): Promise<string> {
    const id = String(record.id);
    this.decisions.set(id, { ...record });
    return id;
  }
  async recordSourceVersion(
    sourceId: string,
    sourceVersionId: string,
    opts: { chunks: readonly unknown[]; factIds: readonly string[] },
  ): Promise<void> {
    this.sourceVersions.set(`${sourceId}|${sourceVersionId}`, [...opts.factIds]);
  }
  async listFactsForOtherVersions(sourceId: string, keepVersionId: string): Promise<Set<string>> {
    const out = new Set<string>();
    const keepKey = `${sourceId}|${keepVersionId}`;
    for (const [k, fids] of this.sourceVersions) {
      if (k.startsWith(`${sourceId}|`) && k !== keepKey) {
        for (const id of fids) out.add(id);
      }
    }
    return out;
  }
  async retireFact(factId: string): Promise<void> {
    const r = this.relations.get(factId);
    if (r) r.isCurrent = false;
  }
  async recordEvidence(record: Record<string, unknown>): Promise<void> {
    this.evidence.push(record);
  }
}

describe("Phase 4 TypeScript extraction, resolution, contradiction & insert", () => {
  it("chunks tokens and markdown headings with exact offsets", () => {
    const norm = normalizeSourceText("\uFEFFa\r\nb\rc\n");
    assert.equal(norm, "a\nb\nc\n");

    const md = "# Root\nHello world.\n## Child\n```sh\n# not a heading\n```\nMore text.\n";
    const chunks = chunkText(md, { mode: "markdown", maxTokens: 64, overlapTokens: 8 });
    assert.deepEqual(
      chunks.map((c) => c.section),
      ["Root", "Root > Child"],
    );
    for (const ch of chunks) {
      assert.equal(verifyQuoteOffset(md, ch.text, ch.startOffset, ch.endOffset), true);
    }
  });

  it("extracts entities, relations, preferences, decisions, and dates via regex", () => {
    const text =
      "Alice works at Acme Inc. since January 15, 2025. Bob founded Hydra Labs using C++. " +
      "Alice prefers TigerGraph.\nDecision: Use fixed generic schema\n";
    const bundle = extractWithRegex(text);
    assert.equal(bundle.tier, "regex");
    assert.ok(bundle.entities.some((e) => e.name === "Acme Inc"));
    assert.ok(bundle.entities.some((e) => e.name === "C++"));
    assert.ok(
      bundle.relations.some(
        (r) => r.fromName === "Alice" && r.type === "WORKS_AT" && r.toName === "Acme Inc",
      ),
    );
    assert.ok(
      bundle.relations.some(
        (r) => r.fromName === "Bob" && r.type === "FOUNDED" && r.toName === "Hydra Labs",
      ),
    );
    assert.ok(bundle.preferences.length >= 1);
    assert.ok(bundle.decisions.length >= 1);
    assert.ok(extractDates(text).some((d) => d.normalized === "2025-01-15"));
  });

  it("extracts structured data with LLMClient and maps errors with redaction", async () => {
    const client: LLMClient = {
      async complete(_prompt, opts) {
        const req = (opts?.schema?.required as string[] | undefined)?.[0];
        if (req === "entities") {
          return JSON.stringify({ entities: [{ name: "Ada", type: "Person", quote: "Ada" }] });
        }
        return { [req ?? "items"]: [] };
      },
    };
    const { bundle, llmCalls } = await extractWithLlm("Ada built the engine.", client);
    assert.equal(llmCalls, 4);
    assert.equal(bundle.entities[0].name, "Ada");

    const err = mapLlmError(
      Object.assign(new Error("Unauthorized sk-1234567890abcdefgh"), { status: 401 }),
    );
    assert.equal(err.code, "llm_auth_failed");
    assert.ok(!err.message.includes("sk-1234567890abcdefgh"));
    assert.ok(err.message.includes("[REDACTED]"));
  });

  it("resolves entities across exact/default/fuzzy/llm and guards externalIds", async () => {
    assert.equal(canonicalName("Acme Inc.", "Organization"), "acme");
    assert.equal(canonicalName("C++", "Technology"), "c_plus_plus");
    assert.ok(levenshteinSimilarity("johnathan", "jonathan") >= 0.85);

    const existing: EntityCandidate[] = [
      { id: "org:acme", name: "Acme Inc.", type: "Organization", externalIds: { lei: "111" } },
    ];
    const ok = await resolveEntities(
      [{ id: "org:acme_2", name: "Acme Corp", type: "Organization" }],
      existing,
      { tier: "default" },
    );
    assert.equal(ok.resolvedIdMap["org:acme_2"], "org:acme");

    await assert.rejects(
      resolveEntities(
        [
          {
            id: "org:acme_3",
            name: "Acme Corp",
            type: "Organization",
            externalIds: { lei: "999" },
          },
        ],
        existing,
        { tier: "default" },
      ),
      (err: unknown) =>
        err instanceof ResolutionConflictError && err.code === "external_id_conflict",
    );
  });

  it("handles contradictions, certified locks, and bounded LLM judge calls", async () => {
    const certOld: RelationRecord = {
      id: "r1",
      fromId: "person:alice",
      type: "CEO_OF",
      toId: "org:acme",
      isCurrent: true,
      certified: true,
    };
    await assert.rejects(
      handleContradiction(
        { id: "r2", fromId: "person:alice", type: "CEO_OF", toId: "org:beta", isCurrent: true },
        [certOld],
        { mode: "supersede" },
      ),
      (err: unknown) => err instanceof RelationCertifiedError && err.code === "relation_certified",
    );

    let calls = 0;
    const judge: LLMClient = {
      async complete() {
        calls += 1;
        return { verdict: "supersede", reason: "moved" };
      },
    };
    const rivals: RelationRecord[] = [
      { id: "a", fromId: "person:alice", type: "WORKS_AT", toId: "org:one", isCurrent: true },
      { id: "b", fromId: "person:alice", type: "WORKS_AT", toId: "org:two", isCurrent: true },
    ];
    const dup = await handleContradiction(
      { id: "dup", fromId: "person:alice", type: "WORKS_AT", toId: "org:one", isCurrent: true },
      rivals,
      { mode: "llm", llm: judge },
    );
    assert.equal(dup.llmCalls, 0);
    assert.equal(calls, 0);

    const out = await handleContradiction(
      { id: "c", fromId: "person:alice", type: "WORKS_AT", toId: "org:three", isCurrent: true },
      rivals,
      { mode: "llm", llm: judge },
    );
    assert.equal(out.llmCalls, 1);
    assert.equal(calls, 1);
    assert.equal(out.supersededIds.length, 2);
  });

  it("supports insert.text skip-if-unchanged and balanced free defaults", async () => {
    const tiers = resolveInsertTiers({ llmProvided: true });
    assert.equal(tiers.extraction, "llm");
    assert.equal(tiers.resolution, "default");
    assert.equal(tiers.contradiction, "warn");

    const backend = new MemoryBackend();
    const insert = new InsertNamespace(backend);
    const r1 = await insert.text("Alice works at Acme Inc.\n", { sourceId: "doc-1" });
    assert.equal(r1.skipped, false);
    assert.ok(r1.relationsUpserted >= 1);

    const r2 = await insert.text("Alice works at Acme Inc.\r\n", { sourceId: "doc-1" });
    assert.equal(r2.skipped, true);

    const r3 = await insert.text("Bob founded Hydra Labs.\n", {
      sourceId: "doc-1",
      replaceSource: true,
    });
    assert.ok(r3.sourceDiff !== null);
    assert.ok(r3.sourceDiff.retired.length >= 1);
  });
});
