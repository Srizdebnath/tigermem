/**
 * Backend-agnostic core graph operations engine for TigerMem (TypeScript).
 *
 * Mirrors Python's `_ops.py` and uses ONLY `GraphPrimitives` methods.
 * Stored JSON document keys use canonical snake_case so Python and TypeScript
 * SDKs share identical wire formats on TigerGraph Savanna Cloud and SQLite.
 */

import { createHash } from "node:crypto";
import { ConflictError, NotFoundError, ValidationError } from "./errors.js";
import {
  chunkId as makeChunkId,
  decisionId as makeDecisionId,
  entityId as makeEntityId,
  evidenceId as makeEvidenceId,
  preferenceId as makePreferenceId,
  relationId as makeRelationId,
  sourceNodeId as makeSourceNodeId,
  textVersionId as makeSourceVersionId,
  normalizeRelType,
  normalizeSourceText,
} from "./ids.js";
import type { GraphPrimitives } from "./protocols.js";
import type { Schema, SchemaViolation, ValidationMode } from "./schema.js";
import { normalizeTerm, similarity } from "./terms.js";

export const LABEL_ENTITY = "Entity";
export const LABEL_PREFERENCE = "Preference";
export const LABEL_DECISION = "Decision";
export const LABEL_SOURCE = "Source";
export const LABEL_SOURCE_VERSION = "SourceVersion";
export const LABEL_CHUNK = "Chunk";
export const LABEL_EVIDENCE = "Evidence";
export const LABEL_MERGE = "MergeRecord";

export const EDGE_HAS_VERSION = "HAS_VERSION";
export const EDGE_HAS_CHUNK = "HAS_CHUNK";
export const EDGE_FROM_CHUNK = "FROM_CHUNK";
export const EDGE_SUPPORTS = "SUPPORTS";
export const EDGE_PREFERENCE = "HAS_PREFERENCE";
export const EDGE_DECIDED_BY = "DECIDED_BY";
export const EDGE_OUTCOME = "OUTCOME";
export const EDGE_ALTERNATIVE = "ALTERNATIVE";

const STRUCTURAL_EDGE_TYPES = new Set([
  EDGE_HAS_VERSION,
  EDGE_HAS_CHUNK,
  EDGE_FROM_CHUNK,
  EDGE_SUPPORTS,
  EDGE_PREFERENCE,
  EDGE_DECIDED_BY,
  EDGE_OUTCOME,
  EDGE_ALTERNATIVE,
]);

type Rec = Record<string, unknown>;

export interface PageResult<T = Rec> {
  items: T[];
  next_cursor: string | null;
  total: number;
}

function utcNow(): string {
  return new Date().toISOString().replace(/\.\d{3}Z$/, "Z");
}

function parseDate(value: unknown): Date | null {
  if (typeof value !== "string" || !value) return null;
  const ms = Date.parse(value);
  return Number.isNaN(ms) ? null : new Date(ms);
}

function shortHash(...parts: string[]): string {
  const h = createHash("blake2b512");
  for (const part of parts) {
    const buf = Buffer.from(part, "utf8");
    const lenBuf = Buffer.alloc(4);
    lenBuf.writeUInt32BE(buf.length, 0);
    h.update(lenBuf);
    h.update(buf);
  }
  return h.digest().subarray(0, 12).toString("hex");
}

function dedupeStrs(values?: readonly string[]): string[] {
  if (!values) return [];
  const out: string[] = [];
  const seen = new Set<string>();
  for (const v of values) {
    if (typeof v !== "string") continue;
    const s = v.trim();
    if (!s) continue;
    const key = normalizeTerm(s);
    if (!seen.has(key)) {
      seen.add(key);
      out.push(s);
    }
  }
  return out;
}

function paginateList<T>(items: T[], limit = 50, cursor?: string | null): PageResult<T> {
  if (limit < 1) {
    throw new ValidationError("limit must be >= 1", {
      code: "invalid_input",
      field: "limit",
    });
  }
  let start = 0;
  if (cursor !== undefined && cursor !== null) {
    const parsed = Number.parseInt(cursor, 10);
    if (Number.isNaN(parsed)) {
      throw new ValidationError(`Invalid pagination cursor '${cursor}'`, {
        code: "invalid_input",
        field: "cursor",
      });
    }
    start = Math.max(0, parsed);
  }
  const pageItems = items.slice(start, start + limit);
  const nextIdx = start + limit;
  return {
    items: pageItems,
    next_cursor: nextIdx < items.length ? String(nextIdx) : null,
    total: items.length,
  };
}

function mergeExternalIds(
  existing: Record<string, string>,
  incoming: Record<string, string>,
  entityId: string,
): Record<string, string> {
  const merged: Record<string, string> = { ...existing };
  for (const [k, v] of Object.entries(incoming)) {
    if (v === undefined || v === null) continue;
    const sv = String(v);
    if (k in merged && merged[k] !== sv) {
      throw new ConflictError(
        `External ID conflict on entity '${entityId}' for key '${k}': existing='${merged[k]}' vs incoming='${sv}'`,
        {
          code: "external_id_conflict",
          field: "external_ids",
          hint: "Verify entity identity or merge entities explicitly after reconciling external IDs.",
        },
      );
    }
    merged[k] = sv;
  }
  return merged;
}

function splitEntityId(entityId: string): [string, string] {
  const idx = entityId.indexOf(":");
  if (idx !== -1) {
    return [entityId.slice(0, idx) || "entity", entityId.slice(idx + 1) || entityId];
  }
  return ["entity", entityId];
}

function edgeToRelation(row: Rec): Rec {
  const props = (
    typeof row.props === "object" && row.props !== null
      ? row.props
      : typeof row.properties === "object" && row.properties !== null
        ? row.properties
        : row
  ) as Rec;
  return {
    id: String(row.edge_id ?? row.id ?? props.id ?? ""),
    from_entity: String(row.from_id ?? props.from_entity ?? ""),
    type: String(row.type ?? row.edge_type ?? props.type ?? ""),
    to_entity: String(row.to_id ?? props.to_entity ?? ""),
    properties: { ...((props.properties as Rec) ?? {}) },
    evidence: [...((props.evidence as unknown[]) ?? [])],
    event_time: props.event_time ?? null,
    valid_to: props.valid_to ?? null,
    known_at: props.known_at ?? null,
    revision: Number(row.revision ?? props.revision ?? 1),
    is_current: Boolean(row.is_current ?? props.is_current ?? true),
    invalidated_by: props.invalidated_by ?? null,
    certified: props.certified ?? null,
    corrections: [...((props.corrections as unknown[]) ?? [])],
    relevance: Number(props.relevance ?? 1.0),
  };
}

function edgeToPreferenceVersion(row: Rec): Rec {
  const props = (
    typeof row.props === "object" && row.props !== null
      ? row.props
      : typeof row.properties === "object" && row.properties !== null
        ? row.properties
        : row
  ) as Rec;
  return {
    id: String(row.edge_id ?? row.id ?? props.id ?? ""),
    subject_entity: String(row.from_id ?? props.subject_entity ?? ""),
    stance: props.stance ?? null,
    key: props.key ?? null,
    value_entity: props.value_entity ?? null,
    strength: Number(props.strength ?? 1.0),
    properties: { ...((props.properties as Rec) ?? {}) },
    evidence: [...((props.evidence as unknown[]) ?? [])],
    event_time: props.event_time ?? null,
    valid_to: props.valid_to ?? null,
    known_at: props.known_at ?? null,
    revision: Number(row.revision ?? props.revision ?? 1),
    is_current: Boolean(row.is_current ?? props.is_current ?? true),
    invalidated_by: props.invalidated_by ?? null,
  };
}

function shallowEqual(a: unknown, b: unknown): boolean {
  return JSON.stringify(a) === JSON.stringify(b);
}

export class GraphOps {
  readonly store: GraphPrimitives;

  constructor(store: GraphPrimitives) {
    this.store = store;
  }

  private async _getAllNodes(ns: string, label: string, pageSize = 1000): Promise<Rec[]> {
    const results: Rec[] = [];
    let idGt: string | undefined;
    while (true) {
      const batch = await this.store.matchNodes(ns, { label, idGt, limit: pageSize });
      if (batch.length === 0) break;
      for (const row of batch) {
        const item: Rec = { ...(row as Rec) };
        if (
          typeof item.properties === "object" &&
          item.properties !== null &&
          !Array.isArray(item.properties)
        ) {
          for (const [k, v] of Object.entries(item.properties as Rec)) {
            if (!(k in item)) item[k] = v;
          }
        }
        results.push(item);
      }
      if (batch.length < pageSize) break;
      const lastId = batch[batch.length - 1]?.id;
      if (typeof lastId !== "string" || lastId === idGt) break;
      idGt = lastId;
    }
    return results;
  }

  private async _getAllEdges(
    ns: string,
    opts: {
      fromLabel?: string | undefined;
      toLabel?: string | undefined;
      edgeType?: string | undefined;
      fromId?: string | undefined;
      toId?: string | undefined;
      currentOnly?: boolean | undefined;
      pageSize?: number | undefined;
    } = {},
  ): Promise<Rec[]> {
    const pageSize = opts.pageSize ?? 1000;
    const results: Rec[] = [];
    let skip = 0;
    while (true) {
      const batch = await this.store.matchEdges(ns, {
        fromLabel: opts.fromLabel,
        toLabel: opts.toLabel,
        edgeType: opts.edgeType,
        fromId: opts.fromId,
        toId: opts.toId,
        currentOnly: opts.currentOnly ?? true,
        skip,
        limit: pageSize,
      });
      if (batch.length === 0) break;
      for (const row of batch) {
        const item: Rec = { ...(row as Rec) };
        if (
          typeof item.properties === "object" &&
          item.properties !== null &&
          !Array.isArray(item.properties)
        ) {
          for (const [k, v] of Object.entries(item.properties as Rec)) {
            if (!(k in item)) item[k] = v;
          }
        }
        results.push(item);
      }
      if (batch.length < pageSize) break;
      skip += batch.length;
    }
    return results;
  }

  // ------------------------------------------------------------------
  // Entities
  // ------------------------------------------------------------------

  async upsertEntity(
    ns: string,
    entityType: string,
    name: string,
    opts: {
      aliases?: readonly string[];
      external_ids?: Record<string, string>;
      properties?: Rec;
      placeholder?: boolean;
      schema?: Schema | null;
      schemaMode?: ValidationMode;
      now?: string;
    } = {},
  ): Promise<{ entity: Rec; created: boolean; warnings: SchemaViolation[] }> {
    if (!name || !String(name).trim()) {
      throw new ValidationError("Entity name cannot be empty", {
        code: "invalid_input",
        field: "name",
      });
    }
    if (!entityType || !String(entityType).trim()) {
      throw new ValidationError("Entity type cannot be empty", {
        code: "invalid_input",
        field: "type",
      });
    }

    const canonType = opts.schema ? opts.schema.canonicalizeEntityType(entityType) : entityType;
    const warnings = opts.schema
      ? opts.schema.validateEntity(canonType, opts.properties, opts.schemaMode)
      : [];

    const eid = makeEntityId(canonType, name);
    const ts = opts.now ?? utcNow();
    const existing = (await this.store.getNode(ns, LABEL_ENTITY, eid)) as Rec | null;

    const incomingAliases = dedupeStrs(opts.aliases);
    const incomingExt = { ...(opts.external_ids ?? {}) };
    const incomingProps = { ...(opts.properties ?? {}) };

    let doc: Rec;
    let created: boolean;
    if (!existing) {
      doc = {
        id: eid,
        type: canonType,
        name: String(name).trim(),
        aliases: incomingAliases,
        external_ids: incomingExt,
        properties: incomingProps,
        placeholder: Boolean(opts.placeholder ?? false),
        created_at: ts,
        updated_at: ts,
        relevance: 1.0,
      };
      created = true;
    } else {
      const mergedExt = mergeExternalIds(
        (existing.external_ids as Record<string, string>) ?? {},
        incomingExt,
        eid,
      );
      const mergedAliases = dedupeStrs([
        ...((existing.aliases as string[]) ?? []),
        ...incomingAliases,
      ]);
      const mergedProps = { ...((existing.properties as Rec) ?? {}), ...incomingProps };
      doc = {
        ...existing,
        id: eid,
        type: existing.type ?? canonType,
        name: existing.name ?? String(name).trim(),
        aliases: mergedAliases,
        external_ids: mergedExt,
        properties: mergedProps,
        placeholder: Boolean(existing.placeholder) && Boolean(opts.placeholder ?? false),
        updated_at: ts,
      };
      created = false;
    }

    await this.store.upsertNode(ns, LABEL_ENTITY, eid, doc);
    return { entity: doc, created, warnings };
  }

  async getEntity(ns: string, entityId: string): Promise<Rec | null> {
    const node = await this.store.getNode(ns, LABEL_ENTITY, entityId);
    return node ? { ...(node as Rec) } : null;
  }

  async requireEntity(ns: string, entityId: string): Promise<Rec> {
    const node = await this.getEntity(ns, entityId);
    if (!node) {
      throw new NotFoundError(`Entity '${entityId}' not found in namespace '${ns}'`, {
        code: "entity_not_found",
        field: "entity_id",
        hint: "Create the entity first or pass placeholders: true.",
      });
    }
    return node;
  }

  async listEntities(
    ns: string,
    opts: {
      entityType?: string | undefined;
      includePlaceholders?: boolean | undefined;
      limit?: number | undefined;
      cursor?: string | null | undefined;
      schema?: Schema | null | undefined;
    } = {},
  ): Promise<PageResult<Rec>> {
    const nodes = await this._getAllNodes(ns, LABEL_ENTITY);
    const targetType =
      opts.schema && opts.entityType
        ? opts.schema.canonicalizeEntityType(opts.entityType)
        : opts.entityType;
    const filtered = nodes
      .filter((n) => (targetType ? n.type === targetType : true))
      .filter((n) => (opts.includePlaceholders === false ? !n.placeholder : true))
      .sort((a, b) => String(a.id ?? "").localeCompare(String(b.id ?? "")));
    return paginateList(filtered, opts.limit ?? 50, opts.cursor);
  }

  async findEntities(
    ns: string,
    query: string,
    opts: {
      entityType?: string | undefined;
      fuzzy?: boolean | undefined;
      threshold?: number | undefined;
      limit?: number | undefined;
      schema?: Schema | null | undefined;
    } = {},
  ): Promise<Rec[]> {
    const nq = normalizeTerm(query);
    if (!nq) return [];
    const targetType =
      opts.schema && opts.entityType
        ? opts.schema.canonicalizeEntityType(opts.entityType)
        : opts.entityType;
    const threshold = opts.threshold ?? 0.6;
    const fuzzy = Boolean(opts.fuzzy ?? false);
    const nodes = await this._getAllNodes(ns, LABEL_ENTITY);
    const scored: Array<[number, Rec]> = [];
    for (const n of nodes) {
      if (targetType && n.type !== targetType) continue;
      const candidates = [String(n.name ?? ""), ...((n.aliases as string[]) ?? []).map(String)];
      let best = 0;
      for (const c of candidates) {
        const nc = normalizeTerm(c);
        if (!nc) continue;
        if (nc === nq) {
          best = 1.0;
          break;
        }
        if (nc.includes(nq)) best = Math.max(best, 0.85);
        if (fuzzy) best = Math.max(best, similarity(nq, nc));
      }
      if (best >= (fuzzy ? threshold : 0.85)) {
        scored.push([best, { ...n, score: Number(best.toFixed(4)) }]);
      }
    }
    scored.sort(
      (a, b) => b[0] - a[0] || String(a[1].id ?? "").localeCompare(String(b[1].id ?? "")),
    );
    return scored.slice(0, opts.limit ?? 20).map(([, item]) => item);
  }

  async updateEntity(
    ns: string,
    entityId: string,
    opts: {
      name?: string | undefined;
      aliases?: readonly string[] | undefined;
      external_ids?: Record<string, string> | undefined;
      properties?: Rec | undefined;
      placeholder?: boolean | undefined;
      schema?: Schema | null | undefined;
      schemaMode?: ValidationMode | undefined;
      now?: string | undefined;
    } = {},
  ): Promise<Rec> {
    const existing = await this.requireEntity(ns, entityId);
    const mergedProps = { ...((existing.properties as Rec) ?? {}), ...(opts.properties ?? {}) };
    if (opts.schema) {
      opts.schema.validateEntity(String(existing.type ?? ""), mergedProps, opts.schemaMode);
    }
    const mergedExt = mergeExternalIds(
      (existing.external_ids as Record<string, string>) ?? {},
      opts.external_ids ?? {},
      entityId,
    );
    const mergedAliases = opts.aliases
      ? dedupeStrs([...((existing.aliases as string[]) ?? []), ...opts.aliases])
      : [...((existing.aliases as string[]) ?? [])];
    const doc: Rec = {
      ...existing,
      name: opts.name !== undefined ? opts.name.trim() : existing.name,
      aliases: mergedAliases,
      external_ids: mergedExt,
      properties: mergedProps,
      placeholder:
        opts.placeholder !== undefined ? opts.placeholder : Boolean(existing.placeholder),
      updated_at: opts.now ?? utcNow(),
    };
    await this.store.upsertNode(ns, LABEL_ENTITY, entityId, doc);
    return doc;
  }

  async retypeEntity(
    ns: string,
    entityId: string,
    newType: string,
    opts: {
      schema?: Schema | null | undefined;
      schemaMode?: ValidationMode | undefined;
      now?: string | undefined;
    } = {},
  ): Promise<Rec> {
    const existing = await this.requireEntity(ns, entityId);
    const canonType = opts.schema ? opts.schema.canonicalizeEntityType(newType) : newType;
    if (opts.schema) {
      opts.schema.validateEntity(canonType, existing.properties as Rec, opts.schemaMode);
    }
    const newId = makeEntityId(canonType, String(existing.name ?? entityId));
    const ts = opts.now ?? utcNow();
    if (newId === entityId) {
      const updated = { ...existing, type: canonType, updated_at: ts };
      await this.store.upsertNode(ns, LABEL_ENTITY, entityId, updated);
      return { old_id: entityId, new_id: newId, rewritten_edges: 0, entity: updated };
    }
    const newDoc = { ...existing, id: newId, type: canonType, updated_at: ts };
    await this.store.upsertNode(ns, LABEL_ENTITY, newId, newDoc);
    const rewrites = await this._rewriteIncidentEdges(ns, entityId, newId);
    await this.store.deleteNode(ns, LABEL_ENTITY, entityId);
    return {
      old_id: entityId,
      new_id: newId,
      rewritten_edges: rewrites.length,
      entity: newDoc,
    };
  }

  async deleteEntity(ns: string, entityId: string): Promise<Rec> {
    const existing = await this.getEntity(ns, entityId);
    if (!existing) return { deleted: false, id: entityId, deleted_edges: 0 };
    const outgoing = await this._getAllEdges(ns, { fromId: entityId, currentOnly: false });
    const incoming = await this._getAllEdges(ns, { toId: entityId, currentOnly: false });
    const seen = new Set<string>();
    let deletedEdges = 0;
    for (const row of [...outgoing, ...incoming]) {
      const eid = String(row.edge_id ?? row.id ?? "");
      const rev = Number(row.revision ?? 1);
      const key = `${eid}#${rev}`;
      if (seen.has(key)) continue;
      seen.add(key);
      await this.store.deleteEdges(ns, eid, [rev]);
      deletedEdges++;
    }
    await this.store.deleteNode(ns, LABEL_ENTITY, entityId);
    return { deleted: true, id: entityId, deleted_edges: deletedEdges };
  }

  async entityEvidence(ns: string, entityId: string): Promise<Rec[]> {
    return this._getEvidenceForTarget(ns, entityId);
  }

  // ------------------------------------------------------------------
  // Relations (bitemporal state machine)
  // ------------------------------------------------------------------

  async createRelation(
    ns: string,
    fromId: string,
    relType: string,
    toId: string,
    opts: {
      properties?: Rec;
      event_time?: string | null;
      valid_to?: string | null;
      known_at?: string | null;
      evidence?: readonly Rec[];
      certified?: Rec | null;
      placeholders?: boolean;
      schema?: Schema | null;
      schemaMode?: ValidationMode;
      now?: string;
    } = {},
  ): Promise<{ relation: Rec; created: boolean; warnings: SchemaViolation[] }> {
    const canonRel = opts.schema ? opts.schema.canonicalizeRelationType(relType) : relType;
    const normRel = normalizeRelType(canonRel);
    const ts = opts.now ?? utcNow();
    const effKnown = opts.known_at ?? ts;

    let fromNode = await this.getEntity(ns, fromId);
    if (!fromNode) {
      if (!opts.placeholders) {
        throw new NotFoundError(`Source entity '${fromId}' not found`, {
          code: "entity_not_found",
          field: "from_entity",
          hint: "Create the source entity first or pass placeholders: true.",
        });
      }
      const [ft, fn] = splitEntityId(fromId);
      fromNode = (await this.upsertEntity(ns, ft, fn, { placeholder: true, now: ts })).entity;
    }

    let toNode = await this.getEntity(ns, toId);
    if (!toNode) {
      if (!opts.placeholders) {
        throw new NotFoundError(`Target entity '${toId}' not found`, {
          code: "entity_not_found",
          field: "to_entity",
          hint: "Create the target entity first or pass placeholders: true.",
        });
      }
      const [tt, tn] = splitEntityId(toId);
      toNode = (await this.upsertEntity(ns, tt, tn, { placeholder: true, now: ts })).entity;
    }

    const warnings = opts.schema
      ? opts.schema.validateRelation(
          normRel,
          String(fromNode.type ?? ""),
          String(toNode.type ?? ""),
          opts.properties,
          opts.schemaMode,
        )
      : [];

    const rid = makeRelationId(fromId, normRel, toId);
    const current = (await this.store.getCurrentEdge(ns, rid)) as Rec | null;
    const newProps = { ...(opts.properties ?? {}) };
    const newEv = [...(opts.evidence ?? [])];
    const evTime = opts.event_time ?? null;
    const validTo = opts.valid_to ?? null;

    let nextRev = 1;
    let created = true;

    if (current) {
      const currRel = edgeToRelation(current);
      if (
        shallowEqual(currRel.properties, newProps) &&
        currRel.event_time === evTime &&
        currRel.valid_to === validTo &&
        (newEv.length === 0 || shallowEqual(currRel.evidence, newEv))
      ) {
        return { relation: currRel, created: false, warnings };
      }
      if (currRel.certified) {
        throw new ConflictError(
          `Relation '${rid}' is certified and cannot be overwritten automatically`,
          {
            code: "relation_certified",
            field: "certified",
            hint: "Revoke certification before modifying this relation.",
          },
        );
      }
      nextRev = Number(currRel.revision) + 1;
      const retiredProps = {
        ...((current.props as Rec) ?? {}),
        is_current: false,
        valid_to: currRel.valid_to ?? evTime ?? ts,
        invalidated_by: `${rid}#r${nextRev}`,
      };
      await this.store.updateCurrentEdge(ns, rid, retiredProps);
      created = false;
    }

    const edgeDoc: Rec = {
      id: rid,
      from_entity: fromId,
      type: normRel,
      to_entity: toId,
      properties: newProps,
      evidence: newEv,
      event_time: evTime,
      valid_to: validTo,
      known_at: effKnown,
      revision: nextRev,
      is_current: true,
      invalidated_by: null,
      certified: opts.certified ? { ...opts.certified } : null,
      corrections: [],
      relevance: 1.0,
    };
    await this.store.createEdge(
      ns,
      normRel,
      rid,
      LABEL_ENTITY,
      fromId,
      LABEL_ENTITY,
      toId,
      edgeDoc,
      { revision: nextRev, isCurrent: true },
    );
    return { relation: edgeDoc, created, warnings };
  }

  async getRelation(ns: string, relationId: string): Promise<Rec | null> {
    const versions = await this.store.listEdgeVersions(ns, relationId);
    if (versions.length === 0) return null;
    const current = versions.filter((v) => Boolean((v as Rec).is_current));
    const row = (
      current.length > 0 ? current[current.length - 1] : versions[versions.length - 1]
    ) as Rec;
    return edgeToRelation(row);
  }

  async requireRelation(ns: string, relationId: string): Promise<Rec> {
    const rel = await this.getRelation(ns, relationId);
    if (!rel) {
      throw new NotFoundError(`Relation '${relationId}' not found in namespace '${ns}'`, {
        code: "relation_not_found",
        field: "relation_id",
      });
    }
    return rel;
  }

  async listRelations(
    ns: string,
    opts: {
      fromId?: string | undefined;
      toId?: string | undefined;
      relType?: string | undefined;
      currentOnly?: boolean | undefined;
      limit?: number | undefined;
      cursor?: string | null | undefined;
      schema?: Schema | null | undefined;
    } = {},
  ): Promise<PageResult<Rec>> {
    let normType: string | undefined;
    if (opts.relType) {
      const canon = opts.schema ? opts.schema.canonicalizeRelationType(opts.relType) : opts.relType;
      normType = normalizeRelType(canon);
    }
    const rows = await this._getAllEdges(ns, {
      fromLabel: LABEL_ENTITY,
      toLabel: LABEL_ENTITY,
      edgeType: normType,
      fromId: opts.fromId,
      toId: opts.toId,
      currentOnly: opts.currentOnly ?? true,
    });
    const rels = rows
      .filter((r) => !STRUCTURAL_EDGE_TYPES.has(String(r.type ?? r.edge_type ?? "")))
      .map(edgeToRelation)
      .sort(
        (a, b) =>
          String(a.id).localeCompare(String(b.id)) || Number(b.revision) - Number(a.revision),
      );
    return paginateList(rels, opts.limit ?? 50, opts.cursor);
  }

  async listRelationVersions(ns: string, relationId: string): Promise<Rec[]> {
    const rows = await this.store.listEdgeVersions(ns, relationId);
    return rows
      .map((r) => edgeToRelation(r as Rec))
      .sort((a, b) => Number(a.revision) - Number(b.revision));
  }

  async relationEvidence(ns: string, relationId: string): Promise<Rec[]> {
    const rel = await this.getRelation(ns, relationId);
    const inline = rel ? [...((rel.evidence as Rec[]) ?? [])] : [];
    const linked = await this._getEvidenceForTarget(ns, relationId);
    return [...inline, ...linked];
  }

  async updateRelation(
    ns: string,
    relationId: string,
    opts: {
      properties?: Rec;
      evidence?: readonly Rec[];
      event_time?: string | null;
      valid_to?: string | null;
      known_at?: string | null;
      schema?: Schema | null;
      schemaMode?: ValidationMode;
      now?: string;
    } = {},
  ): Promise<Rec> {
    const curr = await this.requireRelation(ns, relationId);
    if (curr.certified) {
      throw new ConflictError(`Relation '${relationId}' is certified and cannot be updated`, {
        code: "relation_certified",
        field: "certified",
        hint: "Revoke certification before updating this relation.",
      });
    }
    const mergedProps = { ...((curr.properties as Rec) ?? {}), ...(opts.properties ?? {}) };
    const relType = String(curr.type);
    if (opts.schema) {
      const fn = await this.getEntity(ns, String(curr.from_entity));
      const tn = await this.getEntity(ns, String(curr.to_entity));
      opts.schema.validateRelation(
        relType,
        fn ? String(fn.type) : undefined,
        tn ? String(tn.type) : undefined,
        mergedProps,
        opts.schemaMode,
      );
    }
    const ts = opts.now ?? utcNow();
    const nextRev = Number(curr.revision) + 1;
    const rawCurr = (await this.store.getCurrentEdge(ns, relationId)) as Rec | null;
    if (rawCurr) {
      await this.store.updateCurrentEdge(ns, relationId, {
        ...((rawCurr.props ?? rawCurr.properties ?? {}) as Rec),
        is_current: false,
        valid_to: curr.valid_to ?? opts.event_time ?? ts,
        invalidated_by: `${relationId}#r${nextRev}`,
      });
    }
    const newDoc: Rec = {
      ...curr,
      properties: mergedProps,
      evidence: opts.evidence ? [...opts.evidence] : [...((curr.evidence as Rec[]) ?? [])],
      event_time: opts.event_time !== undefined ? opts.event_time : curr.event_time,
      valid_to: opts.valid_to ?? null,
      known_at: opts.known_at ?? ts,
      revision: nextRev,
      is_current: true,
      invalidated_by: null,
      corrections: [],
    };
    await this.store.createEdge(
      ns,
      relType,
      relationId,
      LABEL_ENTITY,
      String(curr.from_entity),
      LABEL_ENTITY,
      String(curr.to_entity),
      newDoc,
      { revision: nextRev, isCurrent: true },
    );
    return newDoc;
  }

  async correctRelation(
    ns: string,
    relationId: string,
    opts: {
      properties?: Rec;
      event_time?: string | null;
      valid_to?: string | null;
      reason?: string | null;
      actor?: string | null;
      now?: string;
    } = {},
  ): Promise<Rec> {
    const curr = await this.requireRelation(ns, relationId);
    if (curr.certified) {
      throw new ConflictError(`Relation '${relationId}' is certified and cannot be corrected`, {
        code: "relation_certified",
        field: "certified",
        hint: "Revoke certification before correcting this relation.",
      });
    }
    const correction = {
      at: opts.now ?? utcNow(),
      actor: opts.actor ?? null,
      reason: opts.reason ?? null,
    };
    const updated: Rec = {
      ...curr,
      properties: { ...((curr.properties as Rec) ?? {}), ...(opts.properties ?? {}) },
      event_time: opts.event_time !== undefined ? opts.event_time : curr.event_time,
      valid_to: opts.valid_to !== undefined ? opts.valid_to : curr.valid_to,
      corrections: [...((curr.corrections as Rec[]) ?? []), correction],
    };
    await this.store.updateCurrentEdge(ns, relationId, updated);
    return updated;
  }

  async endRelation(
    ns: string,
    relationId: string,
    opts: { at?: string; reason?: string; actor?: string } = {},
  ): Promise<Rec> {
    const curr = await this.requireRelation(ns, relationId);
    if (curr.certified) {
      throw new ConflictError(`Relation '${relationId}' is certified and cannot be ended`, {
        code: "relation_certified",
        field: "certified",
        hint: "Revoke certification before ending this relation.",
      });
    }
    const ended: Rec = {
      ...curr,
      is_current: false,
      valid_to: opts.at ?? utcNow(),
      invalidated_by: opts.actor ?? opts.reason ?? "ended",
    };
    await this.store.updateCurrentEdge(ns, relationId, ended);
    return ended;
  }

  async certifyRelation(
    ns: string,
    relationId: string,
    opts: { by?: string; note?: string; revoke?: boolean; now?: string } = {},
  ): Promise<Rec> {
    const curr = await this.requireRelation(ns, relationId);
    const cert = opts.revoke
      ? null
      : { by: opts.by ?? null, note: opts.note ?? null, at: opts.now ?? utcNow() };
    const updated = { ...curr, certified: cert };
    await this.store.updateCurrentEdge(ns, relationId, updated);
    return updated;
  }

  async deleteRelation(ns: string, relationId: string): Promise<Rec> {
    const versions = await this.store.listEdgeVersions(ns, relationId);
    if (versions.length === 0) return { deleted: false, id: relationId, deleted_versions: 0 };
    const first = versions[0] as Rec;
    const relType = String(first.type ?? first.edge_type ?? "");
    const revs = versions.map((v) => Number((v as Rec).revision ?? 1));
    await this.store.deleteEdges(ns, relationId, revs);
    return { deleted: true, id: relationId, deleted_versions: revs.length };
  }

  // ------------------------------------------------------------------
  // Preferences (versioned)
  // ------------------------------------------------------------------

  async createPreference(
    ns: string,
    subjectEntity: string,
    stance: string,
    key: string,
    valueEntity: string,
    opts: {
      strength?: number;
      properties?: Rec;
      evidence?: readonly Rec[];
      event_time?: string | null;
      known_at?: string | null;
      placeholders?: boolean;
      now?: string;
    } = {},
  ): Promise<Rec> {
    const strength = opts.strength ?? 1.0;
    if (strength < 0 || strength > 1) {
      throw new ValidationError("Preference strength must be between 0.0 and 1.0", {
        code: "invalid_input",
        field: "strength",
      });
    }
    const ts = opts.now ?? utcNow();
    if (!(await this.getEntity(ns, subjectEntity))) {
      if (!opts.placeholders) {
        throw new NotFoundError(`Subject entity '${subjectEntity}' not found`, {
          code: "entity_not_found",
          field: "subject_entity",
        });
      }
      const [st, sn] = splitEntityId(subjectEntity);
      await this.upsertEntity(ns, st, sn, { placeholder: true, now: ts });
    }
    const pid = makePreferenceId(subjectEntity, stance, key, valueEntity);
    const existingEdge = (await this.store.getCurrentEdge(ns, pid)) as Rec | null;
    let nextRev = 1;
    if (existingEdge) {
      const curr = edgeToPreferenceVersion(existingEdge);
      nextRev = Number(curr.revision) + 1;
      await this.store.updateCurrentEdge(ns, pid, {
        ...((existingEdge.props ?? existingEdge.properties ?? {}) as Rec),
        is_current: false,
        valid_to: opts.event_time ?? ts,
        invalidated_by: `${pid}#r${nextRev}`,
      });
    }
    const doc: Rec = {
      id: pid,
      subject_entity: subjectEntity,
      stance,
      key,
      value_entity: valueEntity,
      strength,
      properties: { ...(opts.properties ?? {}) },
      evidence: [...(opts.evidence ?? [])],
      event_time: opts.event_time ?? null,
      valid_to: null,
      known_at: opts.known_at ?? ts,
      revision: nextRev,
      is_current: true,
      invalidated_by: null,
    };
    await this.store.upsertNode(ns, LABEL_PREFERENCE, pid, doc);
    await this.store.createEdge(
      ns,
      EDGE_PREFERENCE,
      pid,
      LABEL_ENTITY,
      subjectEntity,
      LABEL_PREFERENCE,
      pid,
      doc,
      { revision: nextRev, isCurrent: true },
    );
    return doc;
  }

  async getPreference(ns: string, preferenceId: string): Promise<Rec | null> {
    const node = await this.store.getNode(ns, LABEL_PREFERENCE, preferenceId);
    return node ? { ...(node as Rec) } : null;
  }

  async listPreferences(
    ns: string,
    opts: {
      subject?: string;
      key?: string;
      stance?: string;
      currentOnly?: boolean;
      limit?: number;
      cursor?: string | null;
    } = {},
  ): Promise<PageResult<Rec>> {
    const nodes = await this._getAllNodes(ns, LABEL_PREFERENCE);
    const out = nodes
      .filter((n) => (opts.subject ? n.subject_entity === opts.subject : true))
      .filter((n) =>
        opts.key ? normalizeTerm(String(n.key ?? "")) === normalizeTerm(opts.key) : true,
      )
      .filter((n) => (opts.stance ? n.stance === opts.stance : true))
      .filter((n) => (opts.currentOnly !== false ? Boolean(n.is_current ?? true) : true))
      .sort((a, b) => String(a.id ?? "").localeCompare(String(b.id ?? "")));
    return paginateList(out, opts.limit ?? 50, opts.cursor);
  }

  async listPreferenceVersions(ns: string, preferenceId: string): Promise<Rec[]> {
    const rows = await this.store.listEdgeVersions(ns, preferenceId);
    return rows
      .map((r) => edgeToPreferenceVersion(r as Rec))
      .sort((a, b) => Number(a.revision) - Number(b.revision));
  }

  async updatePreference(
    ns: string,
    preferenceId: string,
    opts: {
      stance?: string;
      strength?: number;
      value_entity?: string;
      properties?: Rec;
      evidence?: readonly Rec[];
      event_time?: string | null;
      now?: string;
    } = {},
  ): Promise<Rec> {
    const curr = await this.getPreference(ns, preferenceId);
    if (!curr) {
      throw new NotFoundError(`Preference '${preferenceId}' not found`, {
        code: "preference_not_found",
        field: "preference_id",
      });
    }
    const newStrength = opts.strength ?? Number(curr.strength ?? 1.0);
    if (newStrength < 0 || newStrength > 1) {
      throw new ValidationError("Preference strength must be between 0.0 and 1.0", {
        code: "invalid_input",
        field: "strength",
      });
    }
    const ts = opts.now ?? utcNow();
    const nextRev = Number(curr.revision ?? 1) + 1;
    const rawCurr = (await this.store.getCurrentEdge(ns, preferenceId)) as Rec | null;
    if (rawCurr) {
      await this.store.updateCurrentEdge(ns, preferenceId, {
        ...((rawCurr.props ?? rawCurr.properties ?? {}) as Rec),
        is_current: false,
        valid_to: opts.event_time ?? ts,
        invalidated_by: `${preferenceId}#r${nextRev}`,
      });
    }
    const updated: Rec = {
      ...curr,
      stance: opts.stance ?? curr.stance,
      strength: newStrength,
      value_entity: opts.value_entity ?? curr.value_entity,
      properties: { ...((curr.properties as Rec) ?? {}), ...(opts.properties ?? {}) },
      evidence: opts.evidence ? [...opts.evidence] : [...((curr.evidence as Rec[]) ?? [])],
      event_time: opts.event_time !== undefined ? opts.event_time : curr.event_time,
      valid_to: null,
      known_at: ts,
      revision: nextRev,
      is_current: true,
      invalidated_by: null,
    };
    await this.store.upsertNode(ns, LABEL_PREFERENCE, preferenceId, updated);
    await this.store.createEdge(
      ns,
      EDGE_PREFERENCE,
      preferenceId,
      LABEL_ENTITY,
      String(curr.subject_entity),
      LABEL_PREFERENCE,
      preferenceId,
      updated,
      { revision: nextRev, isCurrent: true },
    );
    return updated;
  }

  async deletePreference(ns: string, preferenceId: string): Promise<Rec> {
    const curr = await this.getPreference(ns, preferenceId);
    if (!curr) return { deleted: false, id: preferenceId };
    const versions = await this.store.listEdgeVersions(ns, preferenceId);
    if (versions.length > 0) {
      await this.store.deleteEdges(
        ns,
        preferenceId,
        versions.map((v) => Number((v as Rec).revision ?? 1)),
      );
    }
    await this.store.deleteNode(ns, LABEL_PREFERENCE, preferenceId);
    return { deleted: true, id: preferenceId };
  }

  // ------------------------------------------------------------------
  // Decisions
  // ------------------------------------------------------------------

  private async _validateSteps(ns: string, steps?: readonly string[]): Promise<string[]> {
    if (!steps || steps.length === 0) return [];
    const out: string[] = [];
    for (const sid of steps) {
      const rel = await this.getRelation(ns, sid);
      if (!rel) {
        throw new NotFoundError(`Decision step references missing relation '${sid}'`, {
          code: "relation_not_found",
          field: "steps",
          hint: "Ensure every relation ID in decision.steps exists before creating the decision.",
        });
      }
      out.push(sid);
    }
    return out;
  }

  async createDecision(
    ns: string,
    title: string,
    opts: {
      actor_entity?: string | null;
      summary?: string | null;
      rationale?: string | null;
      status?: string;
      outcome_entity?: string | null;
      alternative_entities?: readonly string[];
      steps?: readonly string[];
      evidence?: readonly Rec[];
      event_time?: string | null;
      properties?: Rec;
      now?: string;
    } = {},
  ): Promise<Rec> {
    if (!title || !title.trim()) {
      throw new ValidationError("Decision title cannot be empty", {
        code: "invalid_input",
        field: "title",
      });
    }
    const validatedSteps = await this._validateSteps(ns, opts.steps);
    const actor = opts.actor_entity ?? null;
    const did = makeDecisionId(actor, title);
    const ts = opts.now ?? utcNow();
    const doc: Rec = {
      id: did,
      actor_entity: actor,
      title: title.trim(),
      summary: opts.summary ?? null,
      rationale: opts.rationale ?? null,
      status: opts.status ?? "decided",
      outcome_entity: opts.outcome_entity ?? null,
      alternative_entities: [...(opts.alternative_entities ?? [])],
      steps: validatedSteps,
      evidence: [...(opts.evidence ?? [])],
      event_time: opts.event_time ?? null,
      properties: { ...(opts.properties ?? {}) },
      created_at: ts,
      updated_at: ts,
    };
    await this.store.upsertNode(ns, LABEL_DECISION, did, doc);
    if (actor) {
      await this.store.createEdge(
        ns,
        EDGE_DECIDED_BY,
        `${did}:actor:${actor}`,
        LABEL_DECISION,
        did,
        LABEL_ENTITY,
        actor,
        { id: `${did}:actor:${actor}` },
      );
    }
    if (opts.outcome_entity) {
      await this.store.createEdge(
        ns,
        EDGE_OUTCOME,
        `${did}:outcome:${opts.outcome_entity}`,
        LABEL_DECISION,
        did,
        LABEL_ENTITY,
        opts.outcome_entity,
        { id: `${did}:outcome:${opts.outcome_entity}` },
      );
    }
    for (const alt of opts.alternative_entities ?? []) {
      await this.store.createEdge(
        ns,
        EDGE_ALTERNATIVE,
        `${did}:alt:${alt}`,
        LABEL_DECISION,
        did,
        LABEL_ENTITY,
        alt,
        { id: `${did}:alt:${alt}` },
      );
    }
    return doc;
  }

  async getDecision(ns: string, decisionId: string): Promise<Rec | null> {
    const node = await this.store.getNode(ns, LABEL_DECISION, decisionId);
    return node ? { ...(node as Rec) } : null;
  }

  async listDecisions(
    ns: string,
    opts: { actor?: string; status?: string; limit?: number; cursor?: string | null } = {},
  ): Promise<PageResult<Rec>> {
    const nodes = await this._getAllNodes(ns, LABEL_DECISION);
    const out = nodes
      .filter((n) => (opts.actor ? n.actor_entity === opts.actor : true))
      .filter((n) => (opts.status ? n.status === opts.status : true))
      .sort((a, b) => String(a.id ?? "").localeCompare(String(b.id ?? "")));
    return paginateList(out, opts.limit ?? 50, opts.cursor);
  }

  async updateDecision(
    ns: string,
    decisionId: string,
    opts: {
      title?: string;
      summary?: string | null;
      rationale?: string | null;
      status?: string;
      outcome_entity?: string | null;
      alternative_entities?: readonly string[];
      steps?: readonly string[];
      evidence?: readonly Rec[];
      properties?: Rec;
      now?: string;
    } = {},
  ): Promise<Rec> {
    const curr = await this.getDecision(ns, decisionId);
    if (!curr) {
      throw new NotFoundError(`Decision '${decisionId}' not found`, {
        code: "decision_not_found",
        field: "decision_id",
      });
    }
    const validatedSteps = opts.steps
      ? await this._validateSteps(ns, opts.steps)
      : [...((curr.steps as string[]) ?? [])];
    const updated: Rec = {
      ...curr,
      title: opts.title !== undefined ? opts.title.trim() : curr.title,
      summary: opts.summary !== undefined ? opts.summary : curr.summary,
      rationale: opts.rationale !== undefined ? opts.rationale : curr.rationale,
      status: opts.status ?? curr.status,
      outcome_entity: opts.outcome_entity !== undefined ? opts.outcome_entity : curr.outcome_entity,
      alternative_entities: opts.alternative_entities
        ? [...opts.alternative_entities]
        : [...((curr.alternative_entities as string[]) ?? [])],
      steps: validatedSteps,
      evidence: opts.evidence ? [...opts.evidence] : [...((curr.evidence as Rec[]) ?? [])],
      properties: { ...((curr.properties as Rec) ?? {}), ...(opts.properties ?? {}) },
      updated_at: opts.now ?? utcNow(),
    };
    await this.store.upsertNode(ns, LABEL_DECISION, decisionId, updated);
    return updated;
  }

  async deleteDecision(ns: string, decisionId: string): Promise<Rec> {
    const curr = await this.getDecision(ns, decisionId);
    if (!curr) return { deleted: false, id: decisionId };
    await this.store.deleteEdgesTouchingByType(ns, LABEL_DECISION, decisionId, EDGE_DECIDED_BY);
    await this.store.deleteEdgesTouchingByType(ns, LABEL_DECISION, decisionId, EDGE_OUTCOME);
    await this.store.deleteEdgesTouchingByType(ns, LABEL_DECISION, decisionId, EDGE_ALTERNATIVE);
    await this.store.deleteNode(ns, LABEL_DECISION, decisionId);
    return { deleted: true, id: decisionId };
  }

  // ------------------------------------------------------------------
  // Sources, Versions, Chunks, Evidence, source_diff, forget_source
  // ------------------------------------------------------------------

  async upsertSource(
    ns: string,
    sourceId: string,
    opts: {
      title?: string | null | undefined;
      uri?: string | null | undefined;
      metadata?: Rec | undefined;
      now?: string | undefined;
    } = {},
  ): Promise<Rec> {
    const sid = makeSourceNodeId(sourceId);
    const ts = opts.now ?? utcNow();
    const existing = (await this.store.getNode(ns, LABEL_SOURCE, sid)) as Rec | null;
    const doc: Rec = {
      id: sid,
      source_id: sourceId,
      title: opts.title !== undefined ? opts.title : (existing?.title ?? null),
      uri: opts.uri !== undefined ? opts.uri : (existing?.uri ?? null),
      metadata: { ...((existing?.metadata as Rec) ?? {}), ...(opts.metadata ?? {}) },
      created_at: existing?.created_at ?? ts,
      updated_at: ts,
    };
    await this.store.upsertNode(ns, LABEL_SOURCE, sid, doc);
    return doc;
  }

  async createSourceVersion(
    ns: string,
    sourceId: string,
    text: string,
    opts: {
      chunks?: readonly Rec[];
      chunkSizes?: readonly number[];
      metadata?: Rec;
      knownAt?: string;
    } = {},
  ): Promise<{ source_version: Rec; unchanged: boolean; chunks: Rec[] }> {
    const normalized = normalizeSourceText(text);
    const sourceDoc = await this.upsertSource(ns, sourceId, {
      ...(opts.knownAt !== undefined ? { now: opts.knownAt } : {}),
    });
    const sid = String(sourceDoc.id);
    const sizeA = opts.chunkSizes?.[0];
    const sizeB = opts.chunkSizes?.[1];
    const sizesPair: readonly [number, number] | null =
      sizeA !== undefined && sizeB !== undefined ? [sizeA, sizeB] : null;
    const svId = makeSourceVersionId(sourceId, normalized, sizesPair);
    const existing = (await this.store.getNode(ns, LABEL_SOURCE_VERSION, svId)) as Rec | null;
    if (existing) {
      return { source_version: existing, unchanged: true, chunks: [] };
    }
    const ts = opts.knownAt ?? utcNow();
    const contentHash = createHash("blake2b512")
      .update(Buffer.from(normalized, "utf8"))
      .digest()
      .subarray(0, 12)
      .toString("hex");
    const svDoc: Rec = {
      id: svId,
      source_id: sourceId,
      source_node_id: sid,
      text_length: normalized.length,
      content_hash: contentHash,
      metadata: { ...(opts.metadata ?? {}) },
      known_at: ts,
    };
    await this.store.upsertNode(ns, LABEL_SOURCE_VERSION, svId, svDoc);
    await this.store.createEdge(
      ns,
      EDGE_HAS_VERSION,
      `${sid}:ver:${svId}`,
      LABEL_SOURCE,
      sid,
      LABEL_SOURCE_VERSION,
      svId,
      { id: `${sid}:ver:${svId}`, known_at: ts },
    );

    const chunkDocs: Rec[] = [];
    for (let idx = 0; idx < (opts.chunks ?? []).length; idx++) {
      const ch = opts.chunks?.[idx] ?? {};
      const cid = makeChunkId(svId, idx);
      const cDoc: Rec = {
        id: cid,
        source_id: sourceId,
        source_version: svId,
        index: idx,
        text: String(ch.text ?? ""),
        start_offset: ch.start_offset ?? null,
        end_offset: ch.end_offset ?? null,
        section: ch.section ?? null,
        metadata: { ...((ch.metadata as Rec) ?? {}) },
      };
      await this.store.upsertNode(ns, LABEL_CHUNK, cid, cDoc);
      await this.store.createEdge(
        ns,
        EDGE_HAS_CHUNK,
        `${svId}:chunk_edge:${idx}`,
        LABEL_SOURCE_VERSION,
        svId,
        LABEL_CHUNK,
        cid,
        { id: `${svId}:chunk_edge:${idx}`, index: idx },
      );
      chunkDocs.push(cDoc);
    }
    return { source_version: svDoc, unchanged: false, chunks: chunkDocs };
  }

  async linkEvidence(
    ns: string,
    targetId: string,
    opts: {
      source_id: string;
      source_version: string;
      target_label?: string;
      chunk_id?: string | null;
      quote?: string | null;
      start_offset?: number | null;
      end_offset?: number | null;
      confidence?: number;
      now?: string;
    },
  ): Promise<Rec> {
    const targetLabel = opts.target_label ?? LABEL_ENTITY;
    const evId = makeEvidenceId(
      targetId,
      opts.source_id,
      opts.source_version,
      opts.chunk_id ?? null,
      opts.quote ?? null,
      opts.start_offset ?? null,
      opts.end_offset ?? null,
    );
    const doc: Rec = {
      id: evId,
      target_id: targetId,
      target_label: targetLabel,
      source_id: opts.source_id,
      source_version: opts.source_version,
      chunk_id: opts.chunk_id ?? null,
      quote: opts.quote ?? null,
      start_offset: opts.start_offset ?? null,
      end_offset: opts.end_offset ?? null,
      confidence: opts.confidence ?? 1.0,
      created_at: opts.now ?? utcNow(),
    };
    await this.store.upsertNode(ns, LABEL_EVIDENCE, evId, doc);
    if (opts.chunk_id) {
      await this.store.createEdge(
        ns,
        EDGE_FROM_CHUNK,
        `${evId}:from:${opts.chunk_id}`,
        LABEL_EVIDENCE,
        evId,
        LABEL_CHUNK,
        opts.chunk_id,
        { id: `${evId}:from:${opts.chunk_id}` },
      );
    }
    if (targetLabel === LABEL_ENTITY) {
      await this.store.createEdge(
        ns,
        EDGE_SUPPORTS,
        `${evId}:supports:${targetId}`,
        LABEL_EVIDENCE,
        evId,
        LABEL_ENTITY,
        targetId,
        { id: `${evId}:supports:${targetId}` },
      );
    }
    return doc;
  }

  private async _getEvidenceForTarget(ns: string, targetId: string): Promise<Rec[]> {
    const nodes = await this._getAllNodes(ns, LABEL_EVIDENCE);
    return nodes
      .filter((n) => n.target_id === targetId)
      .sort((a, b) => String(a.id ?? "").localeCompare(String(b.id ?? "")));
  }

  async listSources(
    ns: string,
    opts: { limit?: number; cursor?: string | null } = {},
  ): Promise<PageResult<Rec>> {
    const nodes = await this._getAllNodes(ns, LABEL_SOURCE);
    nodes.sort((a, b) => String(a.id ?? "").localeCompare(String(b.id ?? "")));
    return paginateList(nodes, opts.limit ?? 50, opts.cursor);
  }

  async listSourceVersions(ns: string, sourceId: string): Promise<Rec[]> {
    const nodes = await this._getAllNodes(ns, LABEL_SOURCE_VERSION);
    return nodes
      .filter((n) => n.source_id === sourceId)
      .sort((a, b) => String(a.known_at ?? "").localeCompare(String(b.known_at ?? "")));
  }

  async computeSourceDiff(
    ns: string,
    oldVersionId: string,
    newVersionId: string,
  ): Promise<{ kept: string[]; added: string[]; retired: string[] }> {
    const evNodes = await this._getAllNodes(ns, LABEL_EVIDENCE);
    const oldTargets = new Set(
      evNodes.filter((n) => n.source_version === oldVersionId).map((n) => String(n.target_id)),
    );
    const newTargets = new Set(
      evNodes.filter((n) => n.source_version === newVersionId).map((n) => String(n.target_id)),
    );
    const kept = [...oldTargets].filter((t) => newTargets.has(t)).sort();
    const added = [...newTargets].filter((t) => !oldTargets.has(t)).sort();
    const retired = [...oldTargets].filter((t) => !newTargets.has(t)).sort();
    return { kept, added, retired };
  }

  async forgetSource(
    ns: string,
    sourceId: string,
    opts: { mode?: "retire" | "erase"; dryRun?: boolean; now?: string } = {},
  ): Promise<Rec> {
    const mode = opts.mode ?? "retire";
    if (mode !== "retire" && mode !== "erase") {
      throw new ValidationError(`Invalid forget mode '${mode}'`, {
        code: "invalid_input",
        field: "mode",
        hint: "Use 'retire' or 'erase'.",
      });
    }
    const ts = opts.now ?? utcNow();
    const dryRun = Boolean(opts.dryRun ?? false);
    const sid = makeSourceNodeId(sourceId);
    const allEv = await this._getAllNodes(ns, LABEL_EVIDENCE);
    const sourceEv = allEv.filter((e) => e.source_id === sourceId);
    const otherTargets = new Set(
      allEv.filter((e) => e.source_id !== sourceId).map((e) => String(e.target_id)),
    );
    const exclusiveTargets = [...new Set(sourceEv.map((e) => String(e.target_id)))]
      .filter((t) => !otherTargets.has(t))
      .sort();
    const svNodes = (await this._getAllNodes(ns, LABEL_SOURCE_VERSION)).filter(
      (n) => n.source_id === sourceId,
    );
    const chunkNodes = (await this._getAllNodes(ns, LABEL_CHUNK)).filter(
      (n) => n.source_id === sourceId,
    );

    const retiredRelations: string[] = [];
    const erasedRelations: string[] = [];

    if (!dryRun) {
      for (const tid of exclusiveTargets) {
        if (tid.startsWith("relation:")) {
          const rel = await this.getRelation(ns, tid);
          if (!rel) continue;
          if (mode === "retire") {
            if (rel.is_current && !rel.certified) {
              await this.endRelation(ns, tid, { at: ts, reason: `source_forgotten:${sourceId}` });
              retiredRelations.push(tid);
            }
          } else {
            await this.deleteRelation(ns, tid);
            erasedRelations.push(tid);
          }
        }
      }
      if (mode === "erase") {
        for (const e of sourceEv) {
          const eid = String(e.id);
          await this.store.deleteEdgesTouchingByType(ns, LABEL_EVIDENCE, eid, EDGE_FROM_CHUNK);
          await this.store.deleteEdgesTouchingByType(ns, LABEL_EVIDENCE, eid, EDGE_SUPPORTS);
          await this.store.deleteNode(ns, LABEL_EVIDENCE, eid);
        }
        for (const ch of chunkNodes) {
          await this.store.deleteNode(ns, LABEL_CHUNK, String(ch.id));
        }
        for (const sv of svNodes) {
          const svId = String(sv.id);
          await this.store.deleteEdgesTouchingByType(
            ns,
            LABEL_SOURCE_VERSION,
            svId,
            EDGE_HAS_CHUNK,
          );
          await this.store.deleteNode(ns, LABEL_SOURCE_VERSION, svId);
        }
        await this.store.deleteEdgesTouchingByType(ns, LABEL_SOURCE, sid, EDGE_HAS_VERSION);
        await this.store.deleteNode(ns, LABEL_SOURCE, sid);
      }
    }

    return {
      source_id: sourceId,
      mode,
      dry_run: dryRun,
      versions_count: svNodes.length,
      chunks_count: chunkNodes.length,
      evidence_count: sourceEv.length,
      exclusive_targets: exclusiveTargets,
      retired_relations: retiredRelations,
      erased_relations: erasedRelations,
    };
  }

  // ------------------------------------------------------------------
  // Entity Merge & Unmerge
  // ------------------------------------------------------------------

  private async _rewriteIncidentEdges(
    ns: string,
    oldEntityId: string,
    newEntityId: string,
  ): Promise<Rec[]> {
    const outgoing = await this._getAllEdges(ns, { fromId: oldEntityId, currentOnly: false });
    const incoming = await this._getAllEdges(ns, { toId: oldEntityId, currentOnly: false });
    const rewrites: Rec[] = [];
    const seen = new Set<string>();

    for (const row of [...outgoing, ...incoming]) {
      const edgeId = String(row.edge_id ?? row.id ?? "");
      const rev = Number(row.revision ?? 1);
      const key = `${edgeId}#${rev}`;
      if (seen.has(key)) continue;
      seen.add(key);

      const edgeType = String(row.type ?? row.edge_type ?? "");
      const fromLabel = String(row.from_label ?? LABEL_ENTITY);
      const toLabel = String(row.to_label ?? LABEL_ENTITY);
      const oldFrom = String(row.from_id ?? "");
      const oldTo = String(row.to_id ?? "");
      const newFrom = fromLabel === LABEL_ENTITY && oldFrom === oldEntityId ? newEntityId : oldFrom;
      const newTo = toLabel === LABEL_ENTITY && oldTo === oldEntityId ? newEntityId : oldTo;
      const isCurrent = Boolean(row.is_current ?? true);
      const props: Rec = { ...((row.props as Rec) ?? {}) };
      if (props.from_entity === oldEntityId) props.from_entity = newFrom;
      if (props.to_entity === oldEntityId) props.to_entity = newTo;
      if (props.subject_entity === oldEntityId) props.subject_entity = newFrom;

      await this.store.deleteEdges(ns, edgeId, [rev]);
      await this.store.createEdge(ns, edgeType, edgeId, fromLabel, newFrom, toLabel, newTo, props, {
        revision: rev,
        isCurrent,
      });
      rewrites.push({
        edge_id: edgeId,
        edge_type: edgeType,
        from_label: fromLabel,
        to_label: toLabel,
        old_from: oldFrom,
        old_to: oldTo,
        new_from: newFrom,
        new_to: newTo,
        revision: rev,
        is_current: isCurrent,
      });
    }
    return rewrites;
  }

  async mergeEntities(
    ns: string,
    survivorId: string,
    absorbedId: string,
    opts: { actor?: string | null; note?: string | null; now?: string } = {},
  ): Promise<Rec> {
    if (survivorId === absorbedId) {
      throw new ValidationError("Cannot merge an entity into itself", {
        code: "invalid_input",
        field: "absorbed_id",
      });
    }
    const survivor = await this.requireEntity(ns, survivorId);
    const absorbed = await this.requireEntity(ns, absorbedId);
    const ts = opts.now ?? utcNow();

    const mergedExt = mergeExternalIds(
      (survivor.external_ids as Record<string, string>) ?? {},
      (absorbed.external_ids as Record<string, string>) ?? {},
      survivorId,
    );
    const mergedAliases = dedupeStrs([
      ...((survivor.aliases as string[]) ?? []),
      String(absorbed.name ?? ""),
      ...((absorbed.aliases as string[]) ?? []),
    ]);
    const mergedProps = {
      ...((absorbed.properties as Rec) ?? {}),
      ...((survivor.properties as Rec) ?? {}),
    };
    const updatedSurvivor: Rec = {
      ...survivor,
      aliases: mergedAliases,
      external_ids: mergedExt,
      properties: mergedProps,
      placeholder: Boolean(survivor.placeholder) && Boolean(absorbed.placeholder),
      updated_at: ts,
    };
    await this.store.upsertNode(ns, LABEL_ENTITY, survivorId, updatedSurvivor);
    const rewrites = await this._rewriteIncidentEdges(ns, absorbedId, survivorId);
    await this.store.deleteNode(ns, LABEL_ENTITY, absorbedId);

    const mergeId = `merge:${shortHash(survivorId, absorbedId, ts)}`;
    const record: Rec = {
      id: mergeId,
      survivor_id: survivorId,
      absorbed_id: absorbedId,
      actor: opts.actor ?? null,
      note: opts.note ?? null,
      rewrites,
      survivor_before: { ...survivor },
      absorbed_snapshot: { ...absorbed },
      created_at: ts,
      unmerged: false,
      unmerged_at: null,
    };
    await this.store.upsertNode(ns, LABEL_MERGE, mergeId, record);
    return record;
  }

  async listMerges(
    ns: string,
    opts: { entityId?: string; limit?: number; cursor?: string | null } = {},
  ): Promise<PageResult<Rec>> {
    let nodes = await this._getAllNodes(ns, LABEL_MERGE);
    if (opts.entityId) {
      nodes = nodes.filter(
        (n) => n.survivor_id === opts.entityId || n.absorbed_id === opts.entityId,
      );
    }
    nodes.sort((a, b) => String(b.created_at ?? "").localeCompare(String(a.created_at ?? "")));
    return paginateList(nodes, opts.limit ?? 50, opts.cursor);
  }

  async unmerge(ns: string, mergeId: string, opts: { now?: string } = {}): Promise<Rec> {
    const record = (await this.store.getNode(ns, LABEL_MERGE, mergeId)) as Rec | null;
    if (!record) {
      throw new NotFoundError(`Merge record '${mergeId}' not found`, {
        code: "not_found",
        field: "merge_id",
      });
    }
    if (record.unmerged) {
      throw new ConflictError(`Merge record '${mergeId}' has already been unmerged`, {
        code: "conflict",
        field: "merge_id",
      });
    }
    const survivorId = String(record.survivor_id);
    const absorbedId = String(record.absorbed_id);
    await this.store.upsertNode(ns, LABEL_ENTITY, absorbedId, {
      ...((record.absorbed_snapshot as Rec) ?? {}),
    });
    if (record.survivor_before) {
      await this.store.upsertNode(ns, LABEL_ENTITY, survivorId, {
        ...(record.survivor_before as Rec),
      });
    }

    let restoredEdges = 0;
    for (const rw of (record.rewrites as Rec[]) ?? []) {
      const edgeId = String(rw.edge_id);
      const rev = Number(rw.revision);
      const edgeType = String(rw.edge_type);
      const fromLabel = String(rw.from_label);
      const toLabel = String(rw.to_label);
      const versions = await this.store.listEdgeVersions(ns, edgeId);
      const target = versions.find((v) => Number((v as Rec).revision ?? 1) === rev) as
        | Rec
        | undefined;
      if (!target) continue;
      const props: Rec = { ...((target.props as Rec) ?? {}) };
      if (props.from_entity === rw.new_from) props.from_entity = rw.old_from;
      if (props.to_entity === rw.new_to) props.to_entity = rw.old_to;
      if (props.subject_entity === rw.new_from) props.subject_entity = rw.old_from;
      await this.store.deleteEdges(ns, edgeId, [rev]);
      await this.store.createEdge(
        ns,
        edgeType,
        edgeId,
        fromLabel,
        String(rw.old_from),
        toLabel,
        String(rw.old_to),
        props,
        { revision: rev, isCurrent: Boolean(rw.is_current ?? true) },
      );
      restoredEdges++;
    }

    const updatedRecord: Rec = {
      ...record,
      unmerged: true,
      unmerged_at: opts.now ?? utcNow(),
    };
    await this.store.upsertNode(ns, LABEL_MERGE, mergeId, updatedRecord);
    return {
      merge_id: mergeId,
      survivor_id: survivorId,
      absorbed_id: absorbedId,
      restored_edges: restoredEdges,
      record: updatedRecord,
    };
  }

  // ------------------------------------------------------------------
  // Maintenance
  // ------------------------------------------------------------------

  async decay(
    ns: string,
    opts: { half_life_days?: number; now?: string; min_score?: number; dry_run?: boolean } = {},
  ): Promise<Rec> {
    const halfLife = opts.half_life_days ?? 30.0;
    if (halfLife <= 0) {
      throw new ValidationError("half_life_days must be > 0", {
        code: "invalid_input",
        field: "half_life_days",
      });
    }
    const refDt = parseDate(opts.now) ?? new Date();
    const minScore = opts.min_score ?? 0.0;
    const dryRun = Boolean(opts.dry_run ?? false);
    const nodes = await this._getAllNodes(ns, LABEL_ENTITY);
    let updated = 0;
    for (const n of nodes) {
      const ts = parseDate(n.updated_at ?? n.created_at);
      if (!ts) continue;
      const ageDays = Math.max(0, (refDt.getTime() - ts.getTime()) / 86_400_000);
      const score = Number(Math.max(minScore, 0.5 ** (ageDays / halfLife)).toFixed(6));
      if (Math.abs(Number(n.relevance ?? 1.0) - score) > 1e-6) {
        updated++;
        if (!dryRun) {
          await this.store.upsertNode(ns, LABEL_ENTITY, String(n.id), { ...n, relevance: score });
        }
      }
    }
    return { updated, scanned: nodes.length, dry_run: dryRun, half_life_days: halfLife };
  }

  async prune(
    ns: string,
    opts: {
      older_than?: string;
      min_relevance?: number;
      orphaned?: boolean;
      max_delete?: number;
      dry_run?: boolean;
    } = {},
  ): Promise<Rec> {
    const cutoff = parseDate(opts.older_than);
    const maxDelete = opts.max_delete ?? 100;
    const dryRun = Boolean(opts.dry_run ?? false);
    const nodes = await this._getAllNodes(ns, LABEL_ENTITY);
    const edges = await this._getAllEdges(ns, { currentOnly: true });
    const connected = new Set<string>();
    for (const e of edges) {
      connected.add(String(e.from_id ?? ""));
      connected.add(String(e.to_id ?? ""));
    }
    const candidates: string[] = [];
    for (const n of nodes) {
      const nid = String(n.id);
      let matched = false;
      if (opts.orphaned && !connected.has(nid)) matched = true;
      if (opts.min_relevance !== undefined && Number(n.relevance ?? 1.0) < opts.min_relevance) {
        matched = true;
      }
      if (cutoff) {
        const ts = parseDate(n.updated_at ?? n.created_at);
        if (ts && ts < cutoff) matched = true;
      }
      if (matched) candidates.push(nid);
      if (candidates.length >= maxDelete) break;
    }
    if (!dryRun) {
      for (const nid of candidates) await this.deleteEntity(ns, nid);
    }
    return { pruned: candidates, count: candidates.length, dry_run: dryRun };
  }

  async duplicateEntities(
    ns: string,
    opts: {
      entityType?: string | undefined;
      threshold?: number | undefined;
      maxComparisons?: number | undefined;
    } = {},
  ): Promise<Rec[]> {
    const threshold = opts.threshold ?? 0.82;
    const maxComparisons = opts.maxComparisons ?? 5000;
    let nodes = await this._getAllNodes(ns, LABEL_ENTITY);
    if (opts.entityType) nodes = nodes.filter((n) => n.type === opts.entityType);
    nodes.sort((a, b) => String(a.id ?? "").localeCompare(String(b.id ?? "")));

    const pairs: Rec[] = [];
    let comparisons = 0;
    for (let i = 0; i < nodes.length && comparisons < maxComparisons; i++) {
      for (let j = i + 1; j < nodes.length && comparisons < maxComparisons; j++) {
        const a = nodes[i];
        const b = nodes[j];
        if (!a || !b || a.type !== b.type) continue;
        comparisons++;
        const score = similarity(String(a.name ?? ""), String(b.name ?? ""));
        if (score >= threshold) {
          pairs.push({
            entity_a: a.id,
            entity_b: b.id,
            type: a.type,
            score: Number(score.toFixed(4)),
          });
        }
      }
    }
    pairs.sort((a, b) => Number(b.score) - Number(a.score));
    return pairs;
  }

  async dedupe(
    ns: string,
    opts: {
      entityType?: string | undefined;
      threshold?: number | undefined;
      dryRun?: boolean | undefined;
      actor?: string | undefined;
    } = {},
  ): Promise<Rec> {
    const dryRun = Boolean(opts.dryRun ?? false);
    const candidates = await this.duplicateEntities(ns, {
      entityType: opts.entityType,
      threshold: opts.threshold ?? 0.92,
    });
    const merges: string[] = [];
    const absorbed = new Set<string>();
    for (const pair of candidates) {
      const a = String(pair.entity_a);
      const b = String(pair.entity_b);
      if (absorbed.has(a) || absorbed.has(b)) continue;
      absorbed.add(b);
      if (!dryRun) {
        const rec = await this.mergeEntities(ns, a, b, {
          actor: opts.actor ?? "maintenance:dedupe",
          note: `auto-dedupe score=${pair.score}`,
        });
        merges.push(String(rec.id));
      } else {
        merges.push(`${a}<-${b}`);
      }
    }
    return { candidates, merges, count: merges.length, dry_run: dryRun };
  }

  async renameType(
    ns: string,
    kind: "entity" | "relation",
    oldType: string,
    newType: string,
  ): Promise<Rec> {
    if (kind !== "entity" && kind !== "relation") {
      throw new ValidationError(`Invalid kind '${kind}'`, {
        code: "invalid_input",
        field: "kind",
        hint: "Use 'entity' or 'relation'.",
      });
    }
    let renamed = 0;
    if (kind === "entity") {
      const nodes = await this._getAllNodes(ns, LABEL_ENTITY);
      for (const n of nodes) {
        if (n.type === oldType) {
          await this.retypeEntity(ns, String(n.id), newType);
          renamed++;
        }
      }
    } else {
      const normOld = normalizeRelType(oldType);
      const normNew = normalizeRelType(newType);
      const rows = await this._getAllEdges(ns, {
        fromLabel: LABEL_ENTITY,
        toLabel: LABEL_ENTITY,
        edgeType: normOld,
        currentOnly: false,
      });
      for (const r of rows) {
        const eid = String(r.edge_id ?? r.id ?? "");
        const rev = Number(r.revision ?? 1);
        const props: Rec = { ...((r.props as Rec) ?? {}), type: normNew };
        await this.store.deleteEdges(ns, eid, [rev]);
        await this.store.createEdge(
          ns,
          normNew,
          eid,
          LABEL_ENTITY,
          String(r.from_id),
          LABEL_ENTITY,
          String(r.to_id),
          props,
          { revision: rev, isCurrent: Boolean(r.is_current ?? true) },
        );
        renamed++;
      }
    }
    return { kind, old_type: oldType, new_type: newType, renamed };
  }

  async migrateAttributes(
    ns: string,
    opts: {
      entityType?: string;
      rename?: Record<string, string>;
      drop?: readonly string[];
      defaults?: Rec;
      dryRun?: boolean;
    } = {},
  ): Promise<Rec> {
    const dryRun = Boolean(opts.dryRun ?? false);
    const dropSet = new Set(opts.drop ?? []);
    const nodes = await this._getAllNodes(ns, LABEL_ENTITY);
    let modified = 0;
    for (const n of nodes) {
      if (opts.entityType && n.type !== opts.entityType) continue;
      const props: Rec = { ...((n.properties as Rec) ?? {}) };
      let changed = false;
      for (const [oldK, newK] of Object.entries(opts.rename ?? {})) {
        if (oldK in props) {
          props[newK] = props[oldK];
          delete props[oldK];
          changed = true;
        }
      }
      for (const k of dropSet) {
        if (k in props) {
          delete props[k];
          changed = true;
        }
      }
      for (const [k, val] of Object.entries(opts.defaults ?? {})) {
        if (!(k in props)) {
          props[k] = val;
          changed = true;
        }
      }
      if (changed) {
        modified++;
        if (!dryRun) {
          await this.store.upsertNode(ns, LABEL_ENTITY, String(n.id), {
            ...n,
            properties: props,
            updated_at: utcNow(),
          });
        }
      }
    }
    return { modified, scanned: nodes.length, dry_run: dryRun };
  }

  async doctor(ns: string): Promise<Rec> {
    const nodesByLabel: Record<string, number> = {};
    for (const label of [
      LABEL_ENTITY,
      LABEL_PREFERENCE,
      LABEL_DECISION,
      LABEL_SOURCE,
      LABEL_SOURCE_VERSION,
      LABEL_CHUNK,
      LABEL_EVIDENCE,
    ]) {
      const count = (await this.store.countNodesByNs(label))[ns] ?? 0;
      if (count) {
        nodesByLabel[label] = count;
      }
    }
    const edgesByType: Record<string, number> = {};
    const currentEdges = await this.store.matchEdges(ns, {
      currentOnly: true,
      limit: 100_000,
    });
    for (const edge of currentEdges) {
      const etype = String(edge.type ?? edge.edge_type ?? "");
      if (etype) {
        edgesByType[etype] = (edgesByType[etype] ?? 0) + 1;
      }
    }
    const totalNodes = await this.store.countNodesInNs(ns);
    const totalEdgeVersions = await this.store.countEdgeVersionsInNs(ns);
    return {
      ns,
      ok: true,
      total_nodes: totalNodes,
      total_edge_versions: totalEdgeVersions,
      nodes_by_label: nodesByLabel,
      edges_by_type: edgesByType,
    };
  }
}
