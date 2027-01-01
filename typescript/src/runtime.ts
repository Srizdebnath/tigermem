/**
 * Runtime configuration, TIGERMEM_* environment loading, and store factory.
 *
 * Precedence:
 * 1. Explicit overrides passed to `loadSettings`.
 * 2. `TIGERMEM_*` environment variables.
 * 3. Safe local defaults (free, deterministic `balanced` preset).
 */

import type { TigerMem, TigerMemOptions } from "./client.js";

export type StoreKind = "tigergraph" | "sqlite";
export type TierLevel = "light" | "balanced" | "max";
export type SchemaMode = "off" | "warn" | "strict";
export type ToolMode = "read" | "write" | "all";

import type { GraphStore } from "./protocols.js";

export const REDACTED = "***REDACTED***";
export const VALID_STORES: readonly string[] = ["tigergraph", "sqlite"];
export const VALID_LEVELS: readonly string[] = ["light", "balanced", "max"];
export const VALID_SCHEMA_MODES: readonly string[] = ["off", "warn", "strict"];
export const VALID_TOOL_MODES: readonly string[] = ["read", "write", "all"];

export const ENV_PREFIX = "TIGERMEM_";
export const SENSITIVE_FIELDS: ReadonlySet<string> = new Set(["tgToken", "tgSecret"]);

export const ENV_MAP: Record<string, string> = {
  store: "TIGERMEM_STORE",
  namespace: "TIGERMEM_NAMESPACE",
  level: "TIGERMEM_LEVEL",
  maxTier: "TIGERMEM_MAX_TIER",
  schemaMode: "TIGERMEM_SCHEMA_MODE",
  tgHost: "TIGERMEM_TG_HOST",
  tgGraph: "TIGERMEM_TG_GRAPH",
  tgToken: "TIGERMEM_TG_TOKEN",
  tgSecret: "TIGERMEM_TG_SECRET",
  tgPort: "TIGERMEM_TG_PORT",
  tgTimeout: "TIGERMEM_TG_TIMEOUT",
  tgVerifySsl: "TIGERMEM_TG_VERIFY_SSL",
  sqlitePath: "TIGERMEM_SQLITE_PATH",
  mcpTools: "TIGERMEM_MCP_TOOLS",
  maxRows: "TIGERMEM_MAX_ROWS",
};

export interface GraphSettingsData {
  store: string;
  namespace: string;
  level: TierLevel;
  maxTier: TierLevel | null;
  schemaMode: SchemaMode;
  tgHost: string | null;
  tgGraph: string | null;
  tgToken: string | null;
  tgSecret: string | null;
  tgPort: number;
  tgTimeout: number;
  tgVerifySsl: boolean;
  sqlitePath: string;
  mcpTools: ToolMode;
  maxRows: number;
}

export type GraphSettingsOverrides = Partial<GraphSettingsData>;
export type StoreFactory = (settings: GraphSettings) => unknown | Promise<unknown>;

const storeRegistry = new Map<string, StoreFactory>();

export function registerStore(name: string, factory: StoreFactory): void {
  const key = name.trim().toLowerCase();
  if (!key) {
    throw new Error("Store name must be non-empty");
  }
  storeRegistry.set(key, factory);
}

export function unregisterStore(name: string): void {
  storeRegistry.delete(name.trim().toLowerCase());
}

export function registeredStores(): string[] {
  return Array.from(new Set([...VALID_STORES, ...storeRegistry.keys()])).sort();
}

function parseBool(value: unknown, fieldName: string): boolean {
  if (typeof value === "boolean") return value;
  if (typeof value === "string") {
    const norm = value.trim().toLowerCase();
    if (norm === "1" || norm === "true" || norm === "yes" || norm === "on") return true;
    if (norm === "0" || norm === "false" || norm === "no" || norm === "off") return false;
  }
  throw new Error(`Invalid boolean for ${fieldName}: ${String(value)}`);
}

function parseIntRange(value: unknown, fieldName: string, min: number, max?: number): number {
  if (typeof value === "boolean") {
    throw new Error(`Invalid integer for ${fieldName}: ${String(value)}`);
  }
  const parsed = typeof value === "number" ? value : Number.parseInt(String(value), 10);
  if (!Number.isInteger(parsed)) {
    throw new Error(`Invalid integer for ${fieldName}: ${String(value)}`);
  }
  if (parsed < min) {
    throw new Error(`${fieldName} must be >= ${min}, got ${parsed}`);
  }
  if (max !== undefined && parsed > max) {
    throw new Error(`${fieldName} must be <= ${max}, got ${parsed}`);
  }
  return parsed;
}

function parsePositiveNumber(value: unknown, fieldName: string): number {
  if (typeof value === "boolean") {
    throw new Error(`Invalid number for ${fieldName}: ${String(value)}`);
  }
  const parsed = typeof value === "number" ? value : Number.parseFloat(String(value));
  if (!Number.isFinite(parsed) || parsed <= 0) {
    throw new Error(`${fieldName} must be > 0, got ${String(value)}`);
  }
  return parsed;
}

function cleanOptionalString(value: unknown): string | null {
  if (value === null || value === undefined) return null;
  const trimmed = String(value).trim();
  return trimmed.length > 0 ? trimmed : null;
}

export function redactSecrets(text: string, settings?: GraphSettings): string {
  let out = text;
  if (settings) {
    for (const secret of [settings.tgToken, settings.tgSecret]) {
      if (secret) {
        out = out.split(secret).join(REDACTED);
      }
    }
  }
  return out;
}

export class GraphSettings implements GraphSettingsData {
  readonly store: string;
  readonly namespace: string;
  readonly level: TierLevel;
  readonly maxTier: TierLevel | null;
  readonly schemaMode: SchemaMode;
  readonly tgHost: string | null;
  readonly tgGraph: string | null;
  readonly tgToken: string | null;
  readonly tgSecret: string | null;
  readonly tgPort: number;
  readonly tgTimeout: number;
  readonly tgVerifySsl: boolean;
  readonly sqlitePath: string;
  readonly mcpTools: ToolMode;
  readonly maxRows: number;

  constructor(input: GraphSettingsOverrides = {}) {
    const rawStore = (input.store ?? "sqlite").trim().toLowerCase();
    if (!rawStore) {
      throw new Error("store must be non-empty");
    }
    if (!VALID_STORES.includes(rawStore) && !storeRegistry.has(rawStore)) {
      throw new Error(
        `Unsupported store '${input.store}'; expected one of: ${registeredStores().join(", ")}`,
      );
    }

    const ns = (input.namespace ?? "default").trim();
    if (!ns) {
      throw new Error("namespace must be non-empty");
    }
    if (Buffer.byteLength(ns, "utf8") > 1024) {
      throw new Error("namespace exceeds 1024 UTF-8 bytes");
    }

    const level = String(input.level ?? "balanced")
      .trim()
      .toLowerCase();
    if (!VALID_LEVELS.includes(level)) {
      throw new Error(`Unsupported level '${level}'; expected one of: ${VALID_LEVELS.join(", ")}`);
    }

    const rawMaxTier = cleanOptionalString(input.maxTier);
    let maxTier: TierLevel | null = null;
    if (rawMaxTier !== null) {
      const normalized = rawMaxTier.toLowerCase();
      if (!VALID_LEVELS.includes(normalized)) {
        throw new Error(
          `Unsupported maxTier '${rawMaxTier}'; expected one of: ${VALID_LEVELS.join(", ")}`,
        );
      }
      maxTier = normalized as TierLevel;
    }

    const schemaMode = String(input.schemaMode ?? "warn")
      .trim()
      .toLowerCase();
    if (!VALID_SCHEMA_MODES.includes(schemaMode)) {
      throw new Error(
        `Unsupported schemaMode '${schemaMode}'; expected one of: ${VALID_SCHEMA_MODES.join(", ")}`,
      );
    }

    const mcpTools = String(input.mcpTools ?? "read")
      .trim()
      .toLowerCase();
    if (!VALID_TOOL_MODES.includes(mcpTools)) {
      throw new Error(
        `Unsupported mcpTools '${mcpTools}'; expected one of: ${VALID_TOOL_MODES.join(", ")}`,
      );
    }

    this.store = rawStore;
    this.namespace = ns;
    this.level = level as TierLevel;
    this.maxTier = maxTier;
    this.schemaMode = schemaMode as SchemaMode;
    this.tgHost = cleanOptionalString(input.tgHost);
    this.tgGraph = cleanOptionalString(input.tgGraph);
    this.tgToken = cleanOptionalString(input.tgToken);
    this.tgSecret = cleanOptionalString(input.tgSecret);
    this.tgPort = parseIntRange(input.tgPort ?? 443, "tgPort", 1, 65535);
    this.tgTimeout = parsePositiveNumber(input.tgTimeout ?? 30, "tgTimeout");
    this.tgVerifySsl = parseBool(input.tgVerifySsl ?? true, "tgVerifySsl");
    this.sqlitePath = (input.sqlitePath ?? ":memory:").trim() || ":memory:";
    this.mcpTools = mcpTools as ToolMode;
    this.maxRows = parseIntRange(input.maxRows ?? 500, "maxRows", 1, 100000);
  }

  static fromEnv(
    env: Record<string, string | undefined> = process.env,
    overrides: GraphSettingsOverrides = {},
  ): GraphSettings {
    const resolved: Record<string, unknown> = {};
    for (const [prop, envName] of Object.entries(ENV_MAP)) {
      const val = env[envName];
      if (val !== undefined && val !== "") {
        resolved[prop] = val;
      }
    }

    if (
      resolved.store === undefined &&
      (resolved.tgHost !== undefined || resolved.tgGraph !== undefined)
    ) {
      resolved.store = "tigergraph";
    }

    for (const [key, value] of Object.entries(overrides)) {
      if (!(key in ENV_MAP)) {
        throw new Error(`Unknown setting override: '${key}'`);
      }
      if (value !== undefined) {
        resolved[key] = value;
      }
    }

    return new GraphSettings(resolved as GraphSettingsOverrides);
  }

  validateForStore(): void {
    if (this.store === "tigergraph") {
      const missing: string[] = [];
      if (!this.tgHost) missing.push("TIGERMEM_TG_HOST (--tg-host)");
      if (!this.tgGraph) missing.push("TIGERMEM_TG_GRAPH (--tg-graph)");
      if (!this.tgToken && !this.tgSecret) missing.push("TIGERMEM_TG_TOKEN or TIGERMEM_TG_SECRET");
      if (missing.length > 0) {
        throw new Error(
          `TigerGraph store configuration incomplete; missing: ${missing.join(", ")}`,
        );
      }
    }
  }

  toSafeObject(): Record<string, unknown> {
    return {
      store: this.store,
      namespace: this.namespace,
      level: this.level,
      maxTier: this.maxTier,
      schemaMode: this.schemaMode,
      tgHost: this.tgHost,
      tgGraph: this.tgGraph,
      tgToken: this.tgToken ? REDACTED : null,
      tgSecret: this.tgSecret ? REDACTED : null,
      tgPort: this.tgPort,
      tgTimeout: this.tgTimeout,
      tgVerifySsl: this.tgVerifySsl,
      sqlitePath: this.sqlitePath,
      mcpTools: this.mcpTools,
      maxRows: this.maxRows,
    };
  }

  toJSON(): Record<string, unknown> {
    return this.toSafeObject();
  }

  toString(): string {
    const entries = Object.entries(this.toSafeObject())
      .map(([k, v]) => `${k}=${JSON.stringify(v)}`)
      .join(", ");
    return `GraphSettings(${entries})`;
  }
}

export async function createStore(settings: GraphSettings): Promise<unknown> {
  settings.validateForStore();

  const customFactory = storeRegistry.get(settings.store);
  if (customFactory) {
    return await customFactory(settings);
  }

  if (settings.store === "sqlite") {
    if (!settings.sqlitePath) {
      throw new Error("sqlitePath is required for SQLite store");
    }
    const mod = await import("./stores/sqlite.js");
    return new mod.SQLiteStore(settings.sqlitePath);
  }

  if (settings.store === "tigergraph") {
    if (!settings.tgHost) {
      throw new Error("tgHost is required for TigerGraph store");
    }
    const mod = await import("./stores/tigergraph.js");
    return new mod.TigerGraphStore({
      host: settings.tgHost,
      ...(settings.tgGraph !== null ? { graph: settings.tgGraph } : {}),
      token: settings.tgToken,
      secret: settings.tgSecret,
      port: settings.tgPort,
      timeoutMs: settings.tgTimeout,
      allowHttp: !settings.tgVerifySsl,
    });
  }

  throw new Error(
    `Unsupported store '${settings.store}'; expected one of: ${registeredStores().join(", ")}`,
  );
}

export async function openClient(
  settings: GraphSettings,
  extraOptions: Partial<TigerMemOptions> = {},
): Promise<TigerMem> {
  const store = await createStore(settings);
  const mod = await import("./client.js");
  return new mod.TigerMem(store as GraphStore, {
    ns: settings.namespace,
    preset: settings.level,
    ...(settings.maxTier !== null ? { maxTier: settings.maxTier } : {}),
    ...extraOptions,
  });
}
