import { ResourceBase } from "./common.js";

export class PreferencesResource extends ResourceBase {
  async get(preferenceId: string) {
    return this._ops.getPreference(this._ns, preferenceId);
  }

  async list(opts?: {
    subject?: string;
    key?: string;
    stance?: string;
    currentOnly?: boolean;
    limit?: number;
    cursor?: string | null;
  }) {
    return this._ops.listPreferences(this._ns, opts);
  }

  async versions(preferenceId: string) {
    return this._ops.listPreferenceVersions(this._ns, preferenceId);
  }

  async create(
    subjectEntity: string,
    stance: string,
    key: string,
    valueEntity: string,
    opts?: {
      strength?: number;
      properties?: Record<string, unknown>;
      evidence?: readonly Record<string, unknown>[];
      event_time?: string | null;
      known_at?: string | null;
      placeholders?: boolean;
    },
  ) {
    return this._ops.createPreference(this._ns, subjectEntity, stance, key, valueEntity, opts);
  }

  async update(
    preferenceId: string,
    opts?: {
      stance?: string;
      strength?: number;
      value_entity?: string;
      properties?: Record<string, unknown>;
      evidence?: readonly Record<string, unknown>[];
      event_time?: string | null;
    },
  ) {
    return this._ops.updatePreference(this._ns, preferenceId, opts);
  }

  async delete(preferenceId: string) {
    return this._ops.deletePreference(this._ns, preferenceId);
  }
}
