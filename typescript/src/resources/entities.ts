import type { ValidationMode } from "../schema.js";
import { ResourceBase } from "./common.js";

export class EntitiesResource extends ResourceBase {
  async get(entityId: string) {
    return this._ops.getEntity(this._ns, entityId);
  }

  async list(opts?: {
    type?: string;
    includePlaceholders?: boolean;
    limit?: number;
    cursor?: string | null;
  }) {
    return this._ops.listEntities(this._ns, {
      entityType: opts?.type,
      includePlaceholders: opts?.includePlaceholders,
      limit: opts?.limit,
      cursor: opts?.cursor,
      schema: this.schema,
    });
  }

  async find(
    query: string,
    opts?: { type?: string; fuzzy?: boolean; threshold?: number; limit?: number },
  ) {
    return this._ops.findEntities(this._ns, query, {
      entityType: opts?.type,
      fuzzy: opts?.fuzzy,
      threshold: opts?.threshold,
      limit: opts?.limit,
      schema: this.schema,
    });
  }

  async create(
    type: string,
    name: string,
    opts?: {
      aliases?: readonly string[];
      external_ids?: Record<string, string>;
      properties?: Record<string, unknown>;
      placeholder?: boolean;
      schemaMode?: ValidationMode;
    },
  ) {
    return this._ops.upsertEntity(this._ns, type, name, {
      ...opts,
      schema: this.schema,
    });
  }

  async update(
    entityId: string,
    opts?: {
      name?: string;
      aliases?: readonly string[];
      external_ids?: Record<string, string>;
      properties?: Record<string, unknown>;
      placeholder?: boolean;
      schemaMode?: ValidationMode;
    },
  ) {
    return this._ops.updateEntity(this._ns, entityId, {
      ...opts,
      schema: this.schema,
    });
  }

  async retype(entityId: string, newType: string, opts?: { schemaMode?: ValidationMode }) {
    return this._ops.retypeEntity(this._ns, entityId, newType, {
      schema: this.schema,
      schemaMode: opts?.schemaMode,
    });
  }

  async delete(entityId: string) {
    return this._ops.deleteEntity(this._ns, entityId);
  }

  async evidence(entityId: string) {
    return this._ops.entityEvidence(this._ns, entityId);
  }

  async merges(opts?: { entityId?: string; limit?: number; cursor?: string | null }) {
    return this._ops.listMerges(this._ns, opts);
  }

  async merge(survivorId: string, absorbedId: string, opts?: { actor?: string; note?: string }) {
    return this._ops.mergeEntities(this._ns, survivorId, absorbedId, opts);
  }

  async unmerge(mergeId: string) {
    return this._ops.unmerge(this._ns, mergeId);
  }
}
