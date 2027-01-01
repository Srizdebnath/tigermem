/**
 * TigerMem TypeScript SDK client entry point.
 */

import {
  type AnswerabilityReport,
  type CitationReport,
  checkAnswerable as checkAnswerableFn,
  checkCitations as checkCitationsFn,
} from "./citations.js";
import type { RelationRecord } from "./contradiction.js";
import { assertReadOnlyCypher } from "./cypherGuard.js";
import { type GraphDiffResult, graphDiff } from "./diff.js";
import type { Chunk } from "./extraction/chunking.js";
import { type InsertBackend, InsertNamespace } from "./insert.js";
import { GraphOps } from "./ops.js";
import type { GraphStore } from "./protocols.js";
import type { EntityCandidate } from "./resolution.js";
import {
  DecisionsResource,
  EntitiesResource,
  MaintenanceResource,
  PreferencesResource,
  RelationsResource,
  SourcesResource,
} from "./resources/index.js";
import {
  type NeighborEntry,
  type PathResult,
  type RetrievalResult,
  type RetrieveOptions,
  type SearchHit,
  type TimestampInput,
  loadGraphFromStore,
  neighborsFromData,
  retrieve as retrieveFn,
  searchFromData,
  shortestPathFromData,
} from "./retrieval.js";
import { type Schema, loadSchema, saveSchema } from "./schema.js";
import { PRESETS, clamp, isCapability, requireLevel } from "./tiers.js";

function utcNowIso(): string {
  return new Date().toISOString();
}

class GraphStoreInsertBackend implements InsertBackend {
  constructor(
    private readonly store: GraphStore,
    private readonly ns: string,
  ) {}

  async hasSourceVersion(sourceId: string, sourceVersionId: string): Promise<boolean> {
    const node = await this.store.getNode(this.ns, "SourceVersion", sourceVersionId);
    if (!node) return false;
    const props = (node.properties ?? {}) as Record<string, unknown>;
    return props.source_id === sourceId;
  }

  async listEntities(): Promise<EntityCandidate[]> {
    const nodes = await this.store.matchNodes(this.ns, { label: "Entity", limit: 100_000 });
    return nodes.map((n) => {
      const props = (n.properties ?? {}) as Record<string, unknown>;
      return {
        id: String(n.id),
        type: String(props.type ?? n.label ?? "Entity"),
        name: String(props.name ?? n.id),
        aliases: Array.isArray(props.aliases) ? props.aliases.map(String) : [],
        externalIds: (props.external_ids ?? props.externalIds ?? {}) as Record<string, string>,
        properties: (props.properties ?? {}) as Record<string, unknown>,
      };
    });
  }

  async upsertEntity(record: Record<string, unknown>): Promise<string> {
    const eid = String(record.id);
    const existing = await this.store.getNode(this.ns, "Entity", eid);
    const now = utcNowIso();
    const exProps = (existing?.properties ?? {}) as Record<string, unknown>;
    const props: Record<string, unknown> = {
      ...record,
      created_at: record.created_at ?? exProps.created_at ?? now,
      updated_at: now,
    };
    await this.store.upsertNode(this.ns, "Entity", eid, props);
    return eid;
  }

  async listCurrentRelations(): Promise<RelationRecord[]> {
    const edges = await this.store.matchEdges(this.ns, { currentOnly: true, limit: 100_000 });
    return edges.map((e) => {
      const props = (e.properties ?? {}) as Record<string, unknown>;
      return {
        id: String(e.id),
        fromId: String(e.from_id),
        type: String(e.type),
        toId: String(e.to_id),
        eventTime: (props.event_time ?? props.eventTime ?? null) as string | null,
        validTo: (props.valid_to ?? props.validTo ?? null) as string | null,
        isCurrent: Boolean(e.is_current ?? true),
        certified: props.certified,
        invalidatedBy: (props.invalidated_by ?? props.invalidatedBy ?? null) as string | null,
        properties: (props.properties ?? {}) as Record<string, unknown>,
      };
    });
  }

  async upsertRelation(record: Record<string, unknown>): Promise<string> {
    const rid = String(record.id);
    const fromId = String(
      record.from_id ?? record.fromId ?? record.from_entity ?? record.fromEntity,
    );
    const toId = String(record.to_id ?? record.toId ?? record.to_entity ?? record.toEntity);
    const relType = String(record.type);
    const now = utcNowIso();

    if (!(await this.store.nodeExists(this.ns, "Entity", fromId))) {
      await this.store.upsertNode(this.ns, "Entity", fromId, {
        id: fromId,
        type: "Entity",
        name: fromId,
        created_at: now,
        updated_at: now,
      });
    }
    if (!(await this.store.nodeExists(this.ns, "Entity", toId))) {
      await this.store.upsertNode(this.ns, "Entity", toId, {
        id: toId,
        type: "Entity",
        name: toId,
        created_at: now,
        updated_at: now,
      });
    }

    const versions = await this.store.listEdgeVersions(this.ns, rid);
    const nextRev =
      versions.length > 0 ? Math.max(...versions.map((v) => Number(v.revision))) + 1 : 1;
    for (const v of versions) {
      if (v.is_current) {
        await this.store.updateCurrentEdge(this.ns, rid, { updated_at: now }, false);
      }
    }
    const props: Record<string, unknown> = {
      ...record,
      created_at: record.created_at ?? now,
      updated_at: now,
    };
    await this.store.createEdge(this.ns, relType, rid, "Entity", fromId, "Entity", toId, props, {
      revision: nextRev,
      isCurrent: true,
    });
    return rid;
  }

  async retireRelation(
    relationId: string,
    opts: { validTo: string | null; invalidatedBy: string | null },
  ): Promise<void> {
    const now = utcNowIso();
    const patch: Record<string, unknown> = {
      valid_to: opts.validTo,
      invalidated_at: opts.validTo ?? now,
      updated_at: now,
    };
    if (opts.invalidatedBy !== null) patch.invalidated_by = opts.invalidatedBy;
    await this.store.updateCurrentEdge(this.ns, relationId, patch, false);
  }

  async upsertPreference(record: Record<string, unknown>): Promise<string> {
    const pid = String(record.id);
    const now = utcNowIso();
    await this.store.upsertNode(this.ns, "Preference", pid, {
      ...record,
      created_at: record.created_at ?? now,
      updated_at: now,
    });
    return pid;
  }

  async upsertDecision(record: Record<string, unknown>): Promise<string> {
    const did = String(record.id);
    const now = utcNowIso();
    await this.store.upsertNode(this.ns, "Decision", did, {
      ...record,
      created_at: record.created_at ?? now,
      updated_at: now,
    });
    return did;
  }

  async recordSourceVersion(
    sourceId: string,
    sourceVersionId: string,
    opts: { chunks: readonly Chunk[]; factIds: readonly string[] },
  ): Promise<void> {
    const now = utcNowIso();
    const chunkIds: string[] = [];
    for (let idx = 0; idx < opts.chunks.length; idx += 1) {
      const chunk = opts.chunks[idx];
      if (!chunk) continue;
      const cid = `${sourceVersionId}:chunk:${idx}`;
      chunkIds.push(cid);
      await this.store.upsertNode(this.ns, "Chunk", cid, {
        id: cid,
        chunk_id: cid,
        source_id: sourceId,
        source_version_id: sourceVersionId,
        index: idx,
        text: chunk.text,
        start_char: chunk.startOffset ?? 0,
        end_char: chunk.endOffset ?? 0,
        heading_path: chunk.section ? [chunk.section] : [],
        created_at: now,
        updated_at: now,
      });
    }
    await this.store.upsertNode(this.ns, "SourceVersion", sourceVersionId, {
      id: sourceVersionId,
      source_id: sourceId,
      source_version_id: sourceVersionId,
      chunk_ids: chunkIds,
      fact_ids: [...opts.factIds],
      created_at: now,
      updated_at: now,
    });
  }

  async listFactsForOtherVersions(sourceId: string, keepVersionId: string): Promise<Set<string>> {
    const svs = await this.store.matchNodes(this.ns, { label: "SourceVersion", limit: 100_000 });
    const keep = new Set<string>();
    const other = new Set<string>();
    for (const sv of svs) {
      const props = (sv.properties ?? {}) as Record<string, unknown>;
      if (props.source_id !== sourceId) continue;
      const fids = Array.isArray(props.fact_ids) ? props.fact_ids.map(String) : [];
      if (props.source_version_id === keepVersionId) {
        for (const f of fids) keep.add(f);
      } else {
        for (const f of fids) other.add(f);
      }
    }
    for (const f of keep) other.delete(f);
    return other;
  }

  async retireFact(factId: string, opts: { sourceId: string }): Promise<void> {
    const now = utcNowIso();
    const updated = await this.store.updateCurrentEdge(
      this.ns,
      factId,
      { invalidated_at: now, retired_from_source: opts.sourceId, updated_at: now },
      false,
    );
    if (updated) return;
    for (const lbl of ["Preference", "Decision", "Entity"]) {
      const node = await this.store.getNode(this.ns, lbl, factId);
      if (node) {
        const props = { ...(node.properties ?? {}) } as Record<string, unknown>;
        props.retired = true;
        props.retired_from_source = opts.sourceId;
        props.updated_at = now;
        await this.store.upsertNode(this.ns, lbl, factId, props);
        return;
      }
    }
  }

  async recordEvidence(record: Record<string, unknown>): Promise<void> {
    const factId = String(record.fact_id ?? "");
    const chunkIdx = String(record.chunk_index ?? 0);
    const svId = String(record.source_version_id ?? "");
    const evId = `ev:${svId}:${factId}:${chunkIdx}`;
    await this.store.upsertNode(this.ns, "Evidence", evId, {
      ...record,
      id: evId,
      created_at: record.created_at ?? utcNowIso(),
    });
  }
}

export interface TigerMemOptions {
  ns?: string;
  schema?: Schema | null;
  preset?: string;
  maxTier?: string;
  tierOverrides?: Record<string, string>;
}

export class TigerMem {
  readonly store: GraphStore;
  readonly ns: string;
  readonly ops: GraphOps;
  readonly entities: EntitiesResource;
  readonly relations: RelationsResource;
  readonly preferences: PreferencesResource;
  readonly decisions: DecisionsResource;
  readonly sources: SourcesResource;
  readonly maintenance: MaintenanceResource;
  readonly insert: InsertNamespace;

  private _schema: Schema | null;
  private readonly _tiers: Record<string, string>;

  constructor(store: GraphStore, opts: TigerMemOptions = {}) {
    this.store = store;
    this.ns = opts.ns ?? "default";
    this._schema = opts.schema ?? null;
    this.ops = new GraphOps(store);

    const level = opts.preset ?? "balanced";
    requireLevel("preset", level);
    let resolved: Record<string, string> = { ...(PRESETS[level] ?? {}) };
    if (opts.tierOverrides) {
      resolved = { ...resolved, ...opts.tierOverrides };
    }
    if (opts.maxTier) {
      const ceiling = opts.maxTier;
      requireLevel("maxTier", ceiling);
      for (const [cap, tier] of Object.entries(resolved)) {
        if (isCapability(cap)) {
          resolved[cap] = clamp(cap, tier, ceiling);
        }
      }
    }
    this._tiers = resolved;

    const getSchema = () => this._schema;
    this.entities = new EntitiesResource(this.ops, this.ns, getSchema);
    this.relations = new RelationsResource(this.ops, this.ns, getSchema);
    this.preferences = new PreferencesResource(this.ops, this.ns, getSchema);
    this.decisions = new DecisionsResource(this.ops, this.ns, getSchema);
    this.sources = new SourcesResource(this.ops, this.ns, getSchema);
    this.maintenance = new MaintenanceResource(this.ops, this.ns, getSchema);
    this.insert = new InsertNamespace(new GraphStoreInsertBackend(store, this.ns));
  }

  get schema(): Schema | null {
    return this._schema;
  }

  get tiers(): Record<string, string> {
    return { ...this._tiers };
  }

  async initialize(): Promise<void> {
    await this.store.initialize();
  }

  async close(): Promise<void> {
    if (this.store.close) await this.store.close();
  }

  async [Symbol.asyncDispose](): Promise<void> {
    await this.close();
  }

  setSchema(schema: Schema | null): void {
    this._schema = schema;
  }

  async saveSchema(schema?: Schema): Promise<Schema> {
    const target = schema ?? this._schema;
    if (!target) {
      throw new Error("No schema provided and no active schema is set");
    }
    const saved = await saveSchema(this.store, this.ns, target);
    this._schema = saved;
    return saved;
  }

  async loadSchema(): Promise<Schema | null> {
    const loaded = await loadSchema(this.store, this.ns);
    this._schema = loaded;
    return loaded;
  }

  async runCypher(
    query: string,
    params: Record<string, unknown> = {},
    opts: { timeout?: number; maxRows?: number } = {},
  ): Promise<Record<string, unknown>[]> {
    const safeQuery = assertReadOnlyCypher(query);
    const maxRows = opts.maxRows ?? 1000;
    const rows = await this.store.runCypher(safeQuery, params, {
      timeoutMs: Math.round((opts.timeout ?? 30) * 1000),
      maxRows,
    });
    const list = Array.isArray(rows) ? (rows as Record<string, unknown>[]) : [];
    return list.slice(0, maxRows);
  }

  async retrieve(query: string, opts: RetrieveOptions = {}): Promise<RetrievalResult> {
    const seeds = (opts.seeds ?? this._tiers.seeds ?? "synonyms") as NonNullable<
      RetrieveOptions["seeds"]
    >;
    const traversal = (opts.traversal ?? this._tiers.traversal ?? "bfs") as NonNullable<
      RetrieveOptions["traversal"]
    >;
    const rerank = (opts.rerank ?? this._tiers.rerank ?? "off") as NonNullable<
      RetrieveOptions["rerank"]
    >;
    const schema = opts.schema ?? (this._schema as RetrieveOptions["schema"] | undefined);
    return retrieveFn(this.store as never, this.ns, query, {
      ...opts,
      seeds,
      traversal,
      rerank,
      ...(schema !== undefined ? { schema } : {}),
    });
  }

  async search(
    query: string,
    opts: {
      kind?: "all" | "entities" | "passages";
      types?: string[];
      limit?: number;
      synonyms?: Record<string, string[]>;
    } = {},
  ): Promise<SearchHit[]> {
    const { nodes } = await loadGraphFromStore(this.store as never, this.ns);
    return searchFromData(query, nodes, opts);
  }

  async neighbors(
    entityId: string,
    opts: Parameters<typeof neighborsFromData>[2] = {},
  ): Promise<NeighborEntry[]> {
    const { edges } = await loadGraphFromStore(this.store as never, this.ns);
    return neighborsFromData(entityId, edges, opts);
  }

  async shortestPath(
    source: string,
    target: string,
    opts: Parameters<typeof shortestPathFromData>[3] = {},
  ): Promise<PathResult> {
    const { edges } = await loadGraphFromStore(this.store as never, this.ns);
    return shortestPathFromData(source, target, edges, opts);
  }

  async checkAnswerable(
    query: string,
    opts: Parameters<typeof checkAnswerableFn>[3] = {},
  ): Promise<AnswerabilityReport> {
    return checkAnswerableFn(this.store as never, this.ns, query, opts);
  }

  checkCitations(
    answer: string,
    retrievalResult: RetrievalResult | unknown[],
    opts: Parameters<typeof checkCitationsFn>[2] = {},
  ): CitationReport {
    const evidence = Array.isArray(retrievalResult) ? retrievalResult : retrievalResult.items;
    return checkCitationsFn(answer, evidence, opts);
  }

  async diff(
    since: TimestampInput,
    opts: {
      until?: TimestampInput;
      entity?: string | null;
      timeline?: boolean;
      limit?: number;
    } = {},
  ): Promise<GraphDiffResult> {
    return graphDiff(this.store as never, this.ns, since, opts.until ?? null, opts);
  }
}
