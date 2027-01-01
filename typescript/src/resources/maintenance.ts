import { ResourceBase } from "./common.js";

export class MaintenanceResource extends ResourceBase {
  async decay(opts?: {
    half_life_days?: number;
    now?: string;
    min_score?: number;
    dry_run?: boolean;
  }) {
    return this._ops.decay(this._ns, opts);
  }

  async prune(opts?: {
    older_than?: string;
    min_relevance?: number;
    orphaned?: boolean;
    max_delete?: number;
    dry_run?: boolean;
  }) {
    return this._ops.prune(this._ns, opts);
  }

  async duplicateEntities(opts?: {
    type?: string;
    threshold?: number;
    maxComparisons?: number;
  }) {
    return this._ops.duplicateEntities(this._ns, {
      entityType: opts?.type,
      threshold: opts?.threshold,
      maxComparisons: opts?.maxComparisons,
    });
  }

  async dedupe(opts?: { type?: string; threshold?: number; dryRun?: boolean; actor?: string }) {
    return this._ops.dedupe(this._ns, {
      entityType: opts?.type,
      threshold: opts?.threshold,
      dryRun: opts?.dryRun,
      actor: opts?.actor,
    });
  }

  async renameType(kind: "entity" | "relation", oldType: string, newType: string) {
    return this._ops.renameType(this._ns, kind, oldType, newType);
  }

  async migrateAttributes(opts?: {
    entityType?: string;
    rename?: Record<string, string>;
    drop?: readonly string[];
    defaults?: Record<string, unknown>;
    dryRun?: boolean;
  }) {
    return this._ops.migrateAttributes(this._ns, opts);
  }

  async doctor() {
    return this._ops.doctor(this._ns);
  }
}
