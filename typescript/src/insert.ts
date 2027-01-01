/**
 * Insert namespace: `insert.text(...)` and `insert.facts(...)` orchestration.
 */

import { createHash } from "node:crypto";
import {
  type ContradictionMode,
  type InsertWarning,
  type RelationRecord,
  handleContradiction,
} from "./contradiction.js";
import {
  type Chunk,
  type ChunkMode,
  chunkText,
  normalizeSourceText,
} from "./extraction/chunking.js";
import { type LLMClient, type PromptTemplate, extractWithLlm } from "./extraction/llmExtractor.js";
import {
  DEFAULT_PASSES,
  type ExtractionBundle,
  type ExtractionPass,
  extractWithRegex,
} from "./extraction/regexExtractor.js";
import {
  type EntityCandidate,
  ResolutionConflictError,
  type ResolutionTier,
  canonicalName,
  checkExternalIdConflict,
  resolveEntities,
} from "./resolution.js";

const EXTRACTION_LADDER = ["off", "regex", "spacy", "llm"] as const;
const RESOLUTION_LADDER = ["exact", "default", "fuzzy", "llm"] as const;
const CONTRADICTION_LADDER = ["off", "warn", "supersede", "llm"] as const;

const CEILINGS: Record<
  "light" | "balanced" | "max",
  { extraction: string; resolution: string; contradiction: string }
> = {
  light: { extraction: "regex", resolution: "exact", contradiction: "warn" },
  balanced: { extraction: "spacy", resolution: "fuzzy", contradiction: "supersede" },
  max: { extraction: "llm", resolution: "llm", contradiction: "llm" },
};

function slug(value: string): string {
  const cleaned = value
    .trim()
    .toLowerCase()
    .replace(/[^a-z0-9]+/g, "_")
    .replace(/^_+|_+$/g, "");
  return cleaned || "entity";
}

function hash24(...parts: string[]): string {
  // Node 20+ supports blake2b512 via node:crypto; take first 24 hex chars (96 bits).
  const h = createHash("blake2b512");
  for (const p of parts) {
    const buf = Buffer.from(p, "utf8");
    h.update(`${buf.length}:`);
    h.update(buf);
  }
  return h.digest("hex").slice(0, 24);
}

export function makeEntityId(type: string, name: string): string {
  return `${slug(type)}:${slug(canonicalName(name, type))}`;
}

export function makeRelationId(fromId: string, relType: string, toId: string): string {
  return `relation:${hash24(fromId, relType.trim().toUpperCase().replace(/\s+/g, "_"), toId)}`;
}

export function computeSourceVersionId(
  sourceId: string,
  normalizedText: string,
  chunkSpec = "",
): string {
  return `sv:${hash24(sourceId, chunkSpec, normalizedText)}`;
}

function clampTier(requested: string, ceiling: string, ladder: readonly string[]): string {
  const idx = Math.max(0, Math.min(ladder.indexOf(requested), ladder.indexOf(ceiling)));
  return ladder[idx] ?? requested;
}

export function resolveInsertTiers(options: {
  extraction?: string | undefined;
  resolution?: ResolutionTier | undefined;
  contradiction?: ContradictionMode | undefined;
  maxTier?: "light" | "balanced" | "max" | undefined;
  llmProvided?: boolean | undefined;
}): { extraction: string; resolution: ResolutionTier; contradiction: ContradictionMode } {
  let ext = options.extraction ?? (options.llmProvided ? "llm" : "regex");
  let res: string = options.resolution ?? "default";
  let con: string = options.contradiction ?? "warn";

  if (options.maxTier) {
    const cap = CEILINGS[options.maxTier];
    ext = clampTier(ext, cap.extraction, EXTRACTION_LADDER);
    res = clampTier(res, cap.resolution, RESOLUTION_LADDER);
    con = clampTier(con, cap.contradiction, CONTRADICTION_LADDER);
  }

  return {
    extraction: ext,
    resolution: res as ResolutionTier,
    contradiction: con as ContradictionMode,
  };
}

export interface SourceDiff {
  kept: string[];
  added: string[];
  retired: string[];
}

export interface InsertResult {
  sourceId: string | null;
  sourceVersionId: string | null;
  skipped: boolean;
  entitiesUpserted: number;
  relationsUpserted: number;
  preferencesUpserted: number;
  decisionsUpserted: number;
  chunksCreated: number;
  evidenceCreated: number;
  supersededRelationIds: string[];
  llmCalls: number;
  tiers: Record<string, string>;
  warnings: InsertWarning[];
  sourceDiff: SourceDiff | null;
}

export interface InsertBackend {
  hasSourceVersion(sourceId: string, sourceVersionId: string): Promise<boolean>;
  listEntities(): Promise<EntityCandidate[]>;
  upsertEntity(record: Record<string, unknown>): Promise<string>;
  listCurrentRelations(): Promise<RelationRecord[]>;
  upsertRelation(record: Record<string, unknown>): Promise<string>;
  retireRelation(
    relationId: string,
    opts: { validTo: string | null; invalidatedBy: string | null },
  ): Promise<void>;
  upsertPreference(record: Record<string, unknown>): Promise<string>;
  upsertDecision(record: Record<string, unknown>): Promise<string>;
  recordSourceVersion(
    sourceId: string,
    sourceVersionId: string,
    opts: { chunks: readonly Chunk[]; factIds: readonly string[] },
  ): Promise<void>;
  listFactsForOtherVersions(sourceId: string, keepVersionId: string): Promise<Set<string>>;
  retireFact(factId: string, opts: { sourceId: string }): Promise<void>;
  recordEvidence(record: Record<string, unknown>): Promise<void>;
}

export class InsertNamespace {
  private backend: InsertBackend;

  constructor(backend: InsertBackend) {
    this.backend = backend;
  }

  async text(
    rawText: string,
    options: {
      sourceId: string;
      eventTime?: string | null;
      chunking?: ChunkMode;
      maxTokens?: number;
      overlapTokens?: number;
      extraction?: string;
      resolution?: ResolutionTier;
      contradiction?: ContradictionMode;
      maxTier?: "light" | "balanced" | "max";
      force?: boolean;
      replaceSource?: boolean;
      placeholders?: boolean;
      llm?: LLMClient;
      instructions?: string;
      prompts?: Partial<Record<ExtractionPass, PromptTemplate>>;
      passes?: readonly ExtractionPass[];
      fuzzyThreshold?: number;
      maxComparisons?: number;
      singleValueTypes?: readonly string[];
    },
  ): Promise<InsertResult> {
    if (!options.sourceId?.trim()) throw new Error("sourceId must be a non-empty string.");
    const normalized = normalizeSourceText(rawText);
    const chunking = options.chunking ?? "tokens";
    const maxTokens = options.maxTokens ?? 512;
    const overlapTokens = options.overlapTokens ?? 64;
    const svId = computeSourceVersionId(
      options.sourceId,
      normalized,
      `${chunking}:${maxTokens}:${overlapTokens}`,
    );

    const tiers = resolveInsertTiers({
      extraction: options.extraction,
      resolution: options.resolution,
      contradiction: options.contradiction,
      maxTier: options.maxTier,
      llmProvided: options.llm !== undefined,
    });

    const result: InsertResult = {
      sourceId: options.sourceId,
      sourceVersionId: svId,
      skipped: false,
      entitiesUpserted: 0,
      relationsUpserted: 0,
      preferencesUpserted: 0,
      decisionsUpserted: 0,
      chunksCreated: 0,
      evidenceCreated: 0,
      supersededRelationIds: [],
      llmCalls: 0,
      tiers: { ...tiers },
      warnings: [],
      sourceDiff: null,
    };

    if (!options.force && (await this.backend.hasSourceVersion(options.sourceId, svId))) {
      result.skipped = true;
      return result;
    }

    const chunks = chunkText(normalized, { mode: chunking, maxTokens, overlapTokens });
    result.chunksCreated = chunks.length;

    if (tiers.extraction === "off") {
      await this.backend.recordSourceVersion(options.sourceId, svId, { chunks, factIds: [] });
      return result;
    }

    const passes = options.passes ?? DEFAULT_PASSES;
    const entities: Array<Record<string, unknown>> = [];
    const relations: Array<Record<string, unknown>> = [];
    const preferences: Array<Record<string, unknown>> = [];
    const decisions: Array<Record<string, unknown>> = [];
    const evidence: Array<Record<string, unknown>> = [];

    for (const ch of chunks) {
      let bundle: ExtractionBundle;
      if (tiers.extraction === "llm" && options.llm) {
        const out = await extractWithLlm(ch.text, options.llm, {
          baseOffset: ch.startOffset,
          section: ch.section,
          instructions: options.instructions,
          prompts: options.prompts,
          passes,
        });
        bundle = out.bundle;
        result.llmCalls += out.llmCalls;
      } else {
        bundle = extractWithRegex(ch.text, { baseOffset: ch.startOffset, passes });
        if (tiers.extraction === "llm" && !options.llm) {
          result.tiers.extraction = "regex";
          result.warnings.push({
            code: "llm_unavailable",
            field: "extraction",
            message: "extraction='llm' requested without llm; fell back to regex.",
          });
        }
      }

      const chunkId = `${svId}:chunk:${ch.index}`;
      for (const ent of bundle.entities) {
        const eid = makeEntityId(ent.type, ent.name);
        entities.push({
          id: eid,
          type: ent.type,
          name: ent.name,
          aliases: ent.aliases,
          properties: ent.properties,
          externalIds: {},
          placeholder: false,
        });
        if (ent.quote) {
          evidence.push({
            targetId: eid,
            sourceId: options.sourceId,
            sourceVersion: svId,
            chunkId,
            quote: ent.quote,
            startOffset: ent.startOffset,
            endOffset: ent.endOffset,
            confidence: ent.confidence,
          });
        }
      }
      for (const rel of bundle.relations) {
        const fromId = makeEntityId(rel.fromType, rel.fromName);
        const toId = makeEntityId(rel.toType, rel.toName);
        const rid = makeRelationId(fromId, rel.type, toId);
        relations.push({
          id: rid,
          fromId,
          fromName: rel.fromName,
          fromType: rel.fromType,
          type: rel.type,
          toId,
          toName: rel.toName,
          toType: rel.toType,
          eventTime: rel.eventTime ?? options.eventTime ?? null,
          properties: rel.properties,
        });
        if (rel.quote) {
          evidence.push({
            targetId: rid,
            sourceId: options.sourceId,
            sourceVersion: svId,
            chunkId,
            quote: rel.quote,
            startOffset: rel.startOffset,
            endOffset: rel.endOffset,
            confidence: rel.confidence,
          });
        }
      }
      for (const pref of bundle.preferences) {
        const subjId = makeEntityId("Entity", pref.subjectName);
        const pid = `preference:${hash24(subjId, pref.stance, pref.key, pref.value)}`;
        preferences.push({
          id: pid,
          subjectId: subjId,
          stance: pref.stance,
          key: pref.key,
          value: pref.value,
          strength: pref.strength,
          eventTime: options.eventTime ?? null,
        });
      }
      for (const dec of bundle.decisions) {
        const actorId = dec.actorName ? makeEntityId("Entity", dec.actorName) : null;
        const did = `decision:${hash24(actorId ?? "none", dec.title.toLowerCase())}`;
        decisions.push({
          id: did,
          actorId,
          title: dec.title,
          summary: dec.summary,
          status: dec.status,
          outcome: dec.outcome,
          eventTime: options.eventTime ?? null,
        });
      }
    }

    const factsOut = await this.facts({
      entities,
      relations,
      preferences,
      decisions,
      evidence,
      sourceId: options.sourceId,
      sourceVersionId: svId,
      eventTime: options.eventTime ?? null,
      resolution: tiers.resolution,
      contradiction: tiers.contradiction,
      replaceSource: options.replaceSource,
      placeholders: options.placeholders,
      llm: options.llm,
      fuzzyThreshold: options.fuzzyThreshold,
      maxComparisons: options.maxComparisons,
      singleValueTypes: options.singleValueTypes,
      chunks,
    });

    return {
      ...factsOut,
      chunksCreated: result.chunksCreated,
      tiers: result.tiers,
      llmCalls: result.llmCalls + factsOut.llmCalls,
      warnings: [...result.warnings, ...factsOut.warnings],
    };
  }

  async facts(options: {
    entities?: readonly Record<string, unknown>[];
    relations?: readonly Record<string, unknown>[];
    preferences?: readonly Record<string, unknown>[];
    decisions?: readonly Record<string, unknown>[];
    evidence?: readonly Record<string, unknown>[];
    sourceId?: string | null;
    sourceVersionId?: string | null;
    eventTime?: string | null;
    resolution?: ResolutionTier;
    contradiction?: ContradictionMode;
    replaceSource?: boolean | undefined;
    placeholders?: boolean | undefined;
    llm?: LLMClient | undefined;
    fuzzyThreshold?: number | undefined;
    maxComparisons?: number | undefined;
    singleValueTypes?: readonly string[] | undefined;
    chunks?: readonly Chunk[];
  }): Promise<InsertResult> {
    const resolution = options.resolution ?? "default";
    const contradiction = options.contradiction ?? "warn";
    const result: InsertResult = {
      sourceId: options.sourceId ?? null,
      sourceVersionId: options.sourceVersionId ?? null,
      skipped: false,
      entitiesUpserted: 0,
      relationsUpserted: 0,
      preferencesUpserted: 0,
      decisionsUpserted: 0,
      chunksCreated: 0,
      evidenceCreated: 0,
      supersededRelationIds: [],
      llmCalls: 0,
      tiers: { extraction: "off", resolution, contradiction },
      warnings: [],
      sourceDiff: null,
    };

    const existingEntities = await this.backend.listEntities();
    const knownIds = new Set(existingEntities.map((e) => e.id));
    const payloads = new Map<string, Record<string, unknown>>();
    const candidates: EntityCandidate[] = [];

    for (const raw of options.entities ?? []) {
      const etype = typeof raw.type === "string" ? raw.type : "Entity";
      const name = typeof raw.name === "string" ? raw.name : String(raw.id ?? "");
      const eid = typeof raw.id === "string" ? raw.id : makeEntityId(etype, name);
      const extIds = (raw.externalIds ?? {}) as Record<string, string>;
      const prev = payloads.get(eid);
      if (prev) {
        const conflict = checkExternalIdConflict(
          prev.externalIds as Record<string, string>,
          extIds,
        );
        if (conflict)
          throw new ResolutionConflictError(
            `External ID conflict on '${conflict}' for '${eid}'.`,
            `externalIds.${conflict}`,
          );
        prev.externalIds = { ...(prev.externalIds as Record<string, string>), ...extIds };
        continue;
      }
      const payload = { ...raw, id: eid, type: etype, name, externalIds: { ...extIds } };
      payloads.set(eid, payload);
      candidates.push({
        id: eid,
        name,
        type: etype,
        aliases: Array.isArray(raw.aliases) ? (raw.aliases as string[]) : [],
        externalIds: { ...extIds },
      });
    }

    const resOut = await resolveEntities(candidates, existingEntities, {
      tier: resolution,
      threshold: options.fuzzyThreshold,
      maxComparisons: options.maxComparisons,
      llm: options.llm,
    });
    result.llmCalls += resOut.llmCalls;

    for (const [eid, payload] of payloads) {
      const targetId = resOut.resolvedIdMap[eid] ?? eid;
      const saved = await this.backend.upsertEntity({ ...payload, id: targetId });
      knownIds.add(saved);
      result.entitiesUpserted += 1;
    }

    const ensureEntity = async (rawId: string, name?: string, type = "Entity"): Promise<string> => {
      const mapped = resOut.resolvedIdMap[rawId] ?? rawId;
      if (knownIds.has(mapped)) return mapped;
      if (options.placeholders) {
        const saved = await this.backend.upsertEntity({
          id: mapped,
          type,
          name: name ?? mapped.split(":")[1]?.replaceAll("_", " ") ?? mapped,
          aliases: [],
          properties: {},
          externalIds: {},
          placeholder: true,
        });
        knownIds.add(saved);
        result.entitiesUpserted += 1;
        return saved;
      }
      return mapped;
    };

    const currentRelations = await this.backend.listCurrentRelations();
    const emittedIds: string[] = [];

    for (const raw of options.relations ?? []) {
      const fromId = await ensureEntity(
        String(raw.fromId),
        raw.fromName as string | undefined,
        String(raw.fromType ?? "Entity"),
      );
      const toId = await ensureEntity(
        String(raw.toId),
        raw.toName as string | undefined,
        String(raw.toType ?? "Entity"),
      );
      const relType = String(raw.type).trim().toUpperCase().replace(/\s+/g, "_");
      const relId = typeof raw.id === "string" ? raw.id : makeRelationId(fromId, relType, toId);
      const relRecord: RelationRecord = {
        id: relId,
        fromId,
        type: relType,
        toId,
        eventTime: (raw.eventTime as string | null | undefined) ?? options.eventTime ?? null,
        isCurrent: true,
        certified: raw.certified,
        properties: (raw.properties as Record<string, unknown> | undefined) ?? {},
      };

      const conOut = await handleContradiction(relRecord, currentRelations, {
        mode: contradiction,
        singleValueTypes: options.singleValueTypes,
        llm: options.llm,
      });
      result.llmCalls += conOut.llmCalls;
      result.warnings.push(...conOut.warnings);
      for (const supId of conOut.supersededIds) {
        await this.backend.retireRelation(supId, {
          validTo: relRecord.eventTime ?? null,
          invalidatedBy: relId,
        });
        result.supersededRelationIds.push(supId);
      }
      if (conOut.action !== "duplicate") {
        const saved = await this.backend.upsertRelation({ ...relRecord });
        currentRelations.push(relRecord);
        result.relationsUpserted += 1;
        emittedIds.push(saved);
      } else {
        emittedIds.push(relId);
      }
    }

    for (const raw of options.preferences ?? []) {
      const saved = await this.backend.upsertPreference({ ...raw });
      result.preferencesUpserted += 1;
      emittedIds.push(saved);
    }
    for (const raw of options.decisions ?? []) {
      const saved = await this.backend.upsertDecision({ ...raw });
      result.decisionsUpserted += 1;
      emittedIds.push(saved);
    }
    for (const ev of options.evidence ?? []) {
      await this.backend.recordEvidence(ev);
      result.evidenceCreated += 1;
    }

    if (options.sourceId && options.sourceVersionId) {
      if (options.replaceSource) {
        const oldFacts = await this.backend.listFactsForOtherVersions(
          options.sourceId,
          options.sourceVersionId,
        );
        const newSet = new Set(emittedIds);
        const kept = [...oldFacts].filter((id) => newSet.has(id)).sort();
        const added = [...newSet].filter((id) => !oldFacts.has(id)).sort();
        const retired = [...oldFacts].filter((id) => !newSet.has(id)).sort();
        for (const fid of retired) {
          await this.backend.retireFact(fid, { sourceId: options.sourceId });
        }
        result.sourceDiff = { kept, added, retired };
      }
      await this.backend.recordSourceVersion(options.sourceId, options.sourceVersionId, {
        chunks: options.chunks ?? [],
        factIds: emittedIds,
      });
    }

    return result;
  }
}
