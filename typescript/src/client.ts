/**
 * TigerMem TypeScript SDK client entry point.
 */

import { assertReadOnlyCypher } from "./cypherGuard.js";
import { GraphOps } from "./ops.js";
import type { GraphStore } from "./protocols.js";
import {
	DecisionsResource,
	EntitiesResource,
	MaintenanceResource,
	PreferencesResource,
	RelationsResource,
	SourcesResource,
} from "./resources/index.js";
import { type Schema, loadSchema, saveSchema } from "./schema.js";
import { PRESETS, clamp, requireLevel } from "./tiers.js";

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
				resolved[cap] = clamp(cap, tier, ceiling);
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
		await this.store.close();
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
			timeout: opts.timeout ?? 30,
			maxRows,
		});
		return rows.slice(0, maxRows);
	}
}
