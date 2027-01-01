import type { GraphOps } from "../ops.js";
import type { Schema } from "../schema.js";

export class ResourceBase {
  protected readonly _ops: GraphOps;
  protected readonly _ns: string;
  protected readonly _getSchema: () => Schema | null;

  constructor(ops: GraphOps, ns: string, getSchema?: () => Schema | null) {
    this._ops = ops;
    this._ns = ns;
    this._getSchema = getSchema ?? (() => null);
  }

  get ns(): string {
    return this._ns;
  }

  get schema(): Schema | null {
    return this._getSchema();
  }
}
