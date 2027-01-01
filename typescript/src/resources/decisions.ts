import { ResourceBase } from "./common.js";

export class DecisionsResource extends ResourceBase {
  async get(decisionId: string) {
    return this._ops.getDecision(this._ns, decisionId);
  }

  async list(opts?: { actor?: string; status?: string; limit?: number; cursor?: string | null }) {
    return this._ops.listDecisions(this._ns, opts);
  }

  async create(
    title: string,
    opts?: {
      actor_entity?: string | null;
      summary?: string | null;
      rationale?: string | null;
      status?: string;
      outcome_entity?: string | null;
      alternative_entities?: readonly string[];
      steps?: readonly string[];
      evidence?: readonly Record<string, unknown>[];
      event_time?: string | null;
      properties?: Record<string, unknown>;
    },
  ) {
    return this._ops.createDecision(this._ns, title, opts);
  }

  async update(
    decisionId: string,
    opts?: {
      title?: string;
      summary?: string | null;
      rationale?: string | null;
      status?: string;
      outcome_entity?: string | null;
      alternative_entities?: readonly string[];
      steps?: readonly string[];
      evidence?: readonly Record<string, unknown>[];
      properties?: Record<string, unknown>;
    },
  ) {
    return this._ops.updateDecision(this._ns, decisionId, opts);
  }

  async delete(decisionId: string) {
    return this._ops.deleteDecision(this._ns, decisionId);
  }
}
