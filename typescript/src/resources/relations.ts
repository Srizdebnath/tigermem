import type { ValidationMode } from "../schema.js";
import { ResourceBase } from "./common.js";

export class RelationsResource extends ResourceBase {
  async get(relationId: string) {
    return this._ops.getRelation(this._ns, relationId);
  }

  async list(opts?: {
    fromId?: string;
    toId?: string;
    type?: string;
    currentOnly?: boolean;
    limit?: number;
    cursor?: string | null;
  }) {
    return this._ops.listRelations(this._ns, {
      fromId: opts?.fromId,
      toId: opts?.toId,
      relType: opts?.type,
      currentOnly: opts?.currentOnly,
      limit: opts?.limit,
      cursor: opts?.cursor,
      schema: this.schema,
    });
  }

  async versions(relationId: string) {
    return this._ops.listRelationVersions(this._ns, relationId);
  }

  async evidence(relationId: string) {
    return this._ops.relationEvidence(this._ns, relationId);
  }

  async create(
    fromEntity: string,
    type: string,
    toEntity: string,
    opts?: {
      properties?: Record<string, unknown>;
      event_time?: string | null;
      valid_to?: string | null;
      known_at?: string | null;
      evidence?: readonly Record<string, unknown>[];
      certified?: Record<string, unknown> | null;
      placeholders?: boolean;
      schemaMode?: ValidationMode;
    },
  ) {
    return this._ops.createRelation(this._ns, fromEntity, type, toEntity, {
      ...opts,
      schema: this.schema,
    });
  }

  async update(
    relationId: string,
    opts?: {
      properties?: Record<string, unknown>;
      evidence?: readonly Record<string, unknown>[];
      event_time?: string | null;
      valid_to?: string | null;
      known_at?: string | null;
      schemaMode?: ValidationMode;
    },
  ) {
    return this._ops.updateRelation(this._ns, relationId, {
      ...opts,
      schema: this.schema,
    });
  }

  async correct(
    relationId: string,
    opts?: {
      properties?: Record<string, unknown>;
      event_time?: string | null;
      valid_to?: string | null;
      reason?: string | null;
      actor?: string | null;
    },
  ) {
    return this._ops.correctRelation(this._ns, relationId, opts);
  }

  async end(relationId: string, opts?: { at?: string; reason?: string; actor?: string }) {
    return this._ops.endRelation(this._ns, relationId, opts);
  }

  async certify(relationId: string, opts?: { by?: string; note?: string; revoke?: boolean }) {
    return this._ops.certifyRelation(this._ns, relationId, opts);
  }

  async delete(relationId: string) {
    return this._ops.deleteRelation(this._ns, relationId);
  }
}
