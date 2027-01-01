// Shared JSON document encoding, composite keys, and error classes for TigerMem TS stores.

export const PK_SEP = "\x1f";
export const EDGE_KEY_SEP = "#";

const FORBIDDEN_KEYS = new Set(["__proto__", "constructor", "prototype"]);

export interface ErrorOptions {
  code?: string;
  field?: string | null;
  hint?: string | null;
  retryable?: boolean;
}

export class StoreError extends Error {
  readonly code: string;
  readonly field: string | null;
  readonly hint: string | null;
  readonly retryable: boolean;

  constructor(message: string, options: ErrorOptions = {}) {
    super(message);
    this.name = "StoreError";
    this.code = options.code ?? "store_error";
    this.field = options.field ?? null;
    this.hint = options.hint ?? null;
    this.retryable = options.retryable ?? false;
  }
}

export class TransientError extends StoreError {
  constructor(message: string, options: ErrorOptions = {}) {
    super(message, {
      ...options,
      code: options.code ?? "transient_error",
      retryable: options.retryable ?? true,
    });
    this.name = "TransientError";
  }
}

export class ValidationError extends StoreError {
  constructor(message: string, options: ErrorOptions = {}) {
    super(message, {
      ...options,
      code: options.code ?? "invalid_input",
      retryable: false,
    });
    this.name = "ValidationError";
  }
}

export type DocObject = Record<string, unknown>;

export interface NodeRecord {
  pk: string;
  ns: string;
  label: string;
  extra_label: string | null;
  id: string;
  properties: DocObject;
}

export interface EdgeRecord {
  edge_key: string;
  ns: string;
  type: string;
  id: string;
  revision: number;
  is_current: boolean;
  from_label: string;
  from_id: string;
  to_label: string;
  to_id: string;
  properties: DocObject;
}

function checkJsonValue(value: unknown, field: string): void {
  if (typeof value === "number" && !Number.isFinite(value)) {
    throw new ValidationError(`Non-finite number not allowed in ${field}.`, {
      code: "invalid_input",
      field,
    });
  }
  if (Array.isArray(value)) {
    for (const item of value) {
      checkJsonValue(item, field);
    }
    return;
  }
  if (value !== null && typeof value === "object") {
    for (const key of Object.keys(value as Record<string, unknown>)) {
      if (FORBIDDEN_KEYS.has(key)) {
        throw new ValidationError(`Forbidden key '${key}' in ${field}.`, {
          code: "invalid_input",
          field,
        });
      }
      checkJsonValue((value as Record<string, unknown>)[key], field);
    }
  }
}

function canonicalize(value: unknown): unknown {
  if (Array.isArray(value)) {
    return value.map(canonicalize);
  }
  if (value !== null && typeof value === "object") {
    const src = value as Record<string, unknown>;
    const sorted: Record<string, unknown> = {};
    for (const key of Object.keys(src).sort()) {
      sorted[key] = canonicalize(src[key]);
    }
    return sorted;
  }
  return value;
}

export function encodeDoc(doc: DocObject | null | undefined, field = "doc"): string {
  if (doc === null || doc === undefined) {
    return "{}";
  }
  if (typeof doc !== "object" || Array.isArray(doc)) {
    throw new ValidationError(`Expected object for ${field}.`, {
      code: "invalid_input",
      field,
    });
  }
  checkJsonValue(doc, field);
  return JSON.stringify(canonicalize(doc));
}

export function decodeDoc(raw: unknown, context = "record"): DocObject {
  if (raw === null || raw === undefined || raw === "") {
    return {};
  }
  if (typeof raw === "object" && !Array.isArray(raw)) {
    return { ...(raw as DocObject) };
  }
  if (typeof raw !== "string") {
    throw new StoreError(`Corrupt JSON document for ${context}: expected string.`, {
      code: "store_error",
    });
  }
  let parsed: unknown;
  try {
    parsed = JSON.parse(raw);
  } catch (err) {
    throw new StoreError(`Corrupt JSON document for ${context}: ${(err as Error).message}`, {
      code: "store_error",
    });
  }
  if (parsed === null || typeof parsed !== "object" || Array.isArray(parsed)) {
    throw new StoreError(`Corrupt JSON document for ${context}: expected JSON object.`, {
      code: "store_error",
    });
  }
  return parsed as DocObject;
}

export function nodePk(ns: string, label: string, nodeId: string): string {
  for (const [name, val] of [
    ["ns", ns],
    ["label", label],
    ["node_id", nodeId],
  ] as const) {
    if (!val || typeof val !== "string") {
      throw new ValidationError(`${name} must be a non-empty string.`, {
        code: "invalid_input",
        field: name,
      });
    }
    if (val.includes(PK_SEP) || val.includes("\x00")) {
      throw new ValidationError(`${name} contains forbidden control separator character.`, {
        code: "invalid_input",
        field: name,
      });
    }
  }
  return `${ns}${PK_SEP}${label}${PK_SEP}${nodeId}`;
}

export function parseNodePk(pk: string): [string, string, string] {
  const parts = pk.split(PK_SEP);
  if (parts.length !== 3 || !parts[0] || !parts[1] || !parts[2]) {
    throw new StoreError(
      `Corrupt TMNode primary key format (expected 3 parts, got ${parts.length}).`,
      {
        code: "store_error",
      },
    );
  }
  return [parts[0], parts[1], parts[2]];
}

export function edgeKey(edgeId: string, revision: number): string {
  if (!edgeId || typeof edgeId !== "string") {
    throw new ValidationError("edge_id must be a non-empty string.", {
      code: "invalid_input",
      field: "edge_id",
    });
  }
  if (!Number.isInteger(revision) || revision < 1) {
    throw new ValidationError("revision must be a positive integer.", {
      code: "invalid_input",
      field: "revision",
    });
  }
  return `${edgeId}${EDGE_KEY_SEP}${revision}`;
}

export function matchProps(doc: DocObject, where?: DocObject | null): boolean {
  if (!where) {
    return true;
  }
  for (const [k, expected] of Object.entries(where)) {
    if (doc[k] !== expected) {
      return false;
    }
  }
  return true;
}

const WRITE_KEYWORDS =
  /\b(CREATE|MERGE|DELETE|DETACH|SET|REMOVE|DROP|ALTER|INSERT|UPDATE|LOAD|INSTALL|CALL\s+dbms)\b/i;

export function assertReadOnlyCypher(query: string): void {
  if (!query || typeof query !== "string" || !query.trim()) {
    throw new ValidationError("Cypher query must be a non-empty string.", {
      code: "invalid_input",
      field: "query",
    });
  }
  const cleaned = query
    .replace(/\/\/[^\n]*/g, " ")
    .replace(/\/\*[\s\S]*?\*\//g, " ")
    .replace(/'(?:\\.|[^'\\])*'/g, "''")
    .replace(/"(?:\\.|[^"\\])*"/g, '""');
  if (WRITE_KEYWORDS.test(cleaned)) {
    throw new ValidationError("Only read-only openCypher queries are allowed.", {
      code: "read_only_query",
      field: "query",
      hint: "Remove write clauses (CREATE, MERGE, SET, DELETE, REMOVE, DROP, ALTER).",
    });
  }
}
