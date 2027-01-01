import { ResourceBase } from "./common.js";

export class SourcesResource extends ResourceBase {
  async list(opts?: { limit?: number; cursor?: string | null }) {
    return this._ops.listSources(this._ns, opts);
  }

  async versions(sourceId: string) {
    return this._ops.listSourceVersions(this._ns, sourceId);
  }

  async diff(oldVersionId: string, newVersionId: string) {
    return this._ops.computeSourceDiff(this._ns, oldVersionId, newVersionId);
  }

  async forget(sourceId: string, opts?: { mode?: "retire" | "erase"; dryRun?: boolean }) {
    return this._ops.forgetSource(this._ns, sourceId, opts);
  }
}
