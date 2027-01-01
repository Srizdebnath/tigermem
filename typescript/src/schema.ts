/**
 * Optional TBox schema, ontology validation, versioning, and metadata drafter.
 */

import { ConflictError, ValidationError } from "./errors.js";
import type { GraphPrimitives } from "./protocols.js";
import { TermIndex, normalizeTerm } from "./terms.js";

export type PropertyType =
  | "string"
  | "int"
  | "float"
  | "bool"
  | "list"
  | "dict"
  | "date"
  | "datetime"
  | "any";

export type ValidationMode = "off" | "warn" | "strict";

export const SCHEMA_NODE_LABEL = "_Meta";
export const SCHEMA_NODE_ID = "schema";

const VALID_MODES = new Set<string>(["off", "warn", "strict"]);
const VALID_PROP_TYPES = new Set<string>([
  "string",
  "int",
  "float",
  "bool",
  "list",
  "dict",
  "date",
  "datetime",
  "any",
]);
const ISO_DATE_RE = /^\d{4}-\d{2}-\d{2}$/;

function toUpperSnake(name: string): string {
  return name
    .trim()
    .replace(/[^A-Za-z0-9]+/g, "_")
    .replace(/([a-z0-9])([A-Z])/g, "$1_$2")
    .replace(/^_+|_+$/g, "")
    .toUpperCase();
}

export interface PropertySpec {
  name: string;
  type?: PropertyType;
  required?: boolean;
  description?: string | null;
  enum?: readonly unknown[];
  default?: unknown;
  min_value?: number;
  max_value?: number;
}

export interface EntityTypeSpec {
  name: string;
  description?: string | null;
  definition?: string | null;
  aliases?: readonly string[];
  synonyms?: readonly string[];
  properties?: Record<string, PropertySpec>;
  mappings?: Record<string, unknown>;
  certified?: boolean;
  allow_extra_properties?: boolean;
}

export interface RelationTypeSpec {
  name: string;
  description?: string | null;
  definition?: string | null;
  from_types?: readonly string[];
  to_types?: readonly string[];
  aliases?: readonly string[];
  synonyms?: readonly string[];
  max_count?: number | null;
  symmetric?: boolean;
  properties?: Record<string, PropertySpec>;
  mappings?: Record<string, unknown>;
  certified?: boolean;
  allow_extra_properties?: boolean;
}

export interface SchemaViolation {
  code: string;
  message: string;
  field?: string | undefined;
  entity_type?: string | undefined;
  relation_type?: string | undefined;
  severity: "warn" | "error";
}

export interface TableColumnSpec {
  name: string;
  type?: string;
  nullable?: boolean;
  primary_key?: boolean;
  description?: string | null;
}

export interface ForeignKeySpec {
  column: string;
  ref_table: string;
  ref_column?: string;
  relation_name?: string;
}

export interface TableSpec {
  name: string;
  columns?: readonly TableColumnSpec[];
  foreign_keys?: readonly ForeignKeySpec[];
  description?: string | null;
}

export interface SchemaInit {
  version?: number;
  name?: string | null;
  description?: string | null;
  entity_types?: Record<string, EntityTypeSpec>;
  relation_types?: Record<string, RelationTypeSpec>;
  mode?: ValidationMode;
  allow_unknown_types?: boolean;
  metadata?: Record<string, unknown>;
}

function matchesType(value: unknown, expected: PropertyType): boolean {
  switch (expected) {
    case "any":
      return true;
    case "string":
      return typeof value === "string";
    case "bool":
      return typeof value === "boolean";
    case "int":
      return typeof value === "number" && Number.isInteger(value);
    case "float":
      return typeof value === "number" && Number.isFinite(value);
    case "list":
      return Array.isArray(value);
    case "dict":
      return typeof value === "object" && value !== null && !Array.isArray(value);
    case "date": {
      if (typeof value !== "string" || !ISO_DATE_RE.test(value)) return false;
      const d = new Date(`${value}T00:00:00Z`);
      return !Number.isNaN(d.getTime()) && d.toISOString().slice(0, 10) === value;
    }
    case "datetime": {
      if (typeof value !== "string") return false;
      return !Number.isNaN(Date.parse(value));
    }
    default:
      return false;
  }
}

function mapSqlType(sqlType: string): PropertyType {
  const t = sqlType.trim().toLowerCase();
  if (t.includes("bool")) return "bool";
  if (t.includes("int") || t.includes("serial")) return "int";
  if (
    t.includes("float") ||
    t.includes("double") ||
    t.includes("real") ||
    t.includes("numeric") ||
    t.includes("decimal")
  ) {
    return "float";
  }
  if (t.includes("timestamp") || t.includes("datetime")) return "datetime";
  if (t === "date") return "date";
  if (t.includes("json") || t.includes("map") || t.includes("dict")) return "dict";
  if (t.includes("array") || t.includes("list") || t.endsWith("[]")) return "list";
  return "string";
}

export class Schema {
  readonly version: number;
  readonly name: string | null;
  readonly description: string | null;
  readonly entity_types: Record<string, EntityTypeSpec>;
  readonly relation_types: Record<string, RelationTypeSpec>;
  readonly mode: ValidationMode;
  readonly allow_unknown_types: boolean;
  readonly metadata: Record<string, unknown>;

  private readonly _entityAliasMap = new Map<string, string>();
  private readonly _relationAliasMap = new Map<string, string>();

  constructor(init: SchemaInit = {}) {
    const mode = init.mode ?? "warn";
    if (!VALID_MODES.has(mode)) {
      throw new ValidationError(`Invalid schema validation mode '${mode}'`, {
        code: "invalid_input",
        field: "mode",
        hint: "Use one of: 'off', 'warn', 'strict'.",
      });
    }
    const version = init.version ?? 1;
    if (version < 1) {
      throw new ValidationError("Schema version must be >= 1", {
        code: "invalid_input",
        field: "version",
      });
    }
    this.version = version;
    this.name = init.name ?? null;
    this.description = init.description ?? null;
    this.mode = mode;
    this.allow_unknown_types = init.allow_unknown_types ?? true;
    this.metadata = { ...(init.metadata ?? {}) };
    this.entity_types = { ...(init.entity_types ?? {}) };
    this.relation_types = { ...(init.relation_types ?? {}) };

    // Write-time alias maps (NEVER include synonyms!)
    for (const [canonical, spec] of Object.entries(this.entity_types)) {
      this._entityAliasMap.set(normalizeTerm(canonical), canonical);
      for (const alias of spec.aliases ?? []) {
        this._entityAliasMap.set(normalizeTerm(alias), canonical);
      }
    }
    for (const [canonical, spec] of Object.entries(this.relation_types)) {
      this._relationAliasMap.set(normalizeTerm(canonical), canonical);
      for (const alias of spec.aliases ?? []) {
        this._relationAliasMap.set(normalizeTerm(alias), canonical);
      }
    }
  }

  canonicalizeEntityType(name: string): string {
    return this._entityAliasMap.get(normalizeTerm(name)) ?? name;
  }

  canonicalizeRelationType(name: string): string {
    return this._relationAliasMap.get(normalizeTerm(name)) ?? name;
  }

  termIndex(): TermIndex {
    const entries = [
      ...Object.entries(this.entity_types).map(([canonical, spec]) => ({
        canonical,
        kind: "entity_type" as const,
        aliases: spec.aliases ?? [],
        synonyms: spec.synonyms ?? [],
        definition: spec.definition ?? spec.description ?? null,
      })),
      ...Object.entries(this.relation_types).map(([canonical, spec]) => ({
        canonical,
        kind: "relation_type" as const,
        aliases: spec.aliases ?? [],
        synonyms: spec.synonyms ?? [],
        definition: spec.definition ?? spec.description ?? null,
      })),
    ];
    return new TermIndex(entries);
  }

  private _validateProperties(
    properties: Record<string, unknown> | undefined,
    specs: Record<string, PropertySpec>,
    allowExtra: boolean,
    opts: { entity_type?: string; relation_type?: string; severity: "warn" | "error" },
  ): SchemaViolation[] {
    const props = properties ?? {};
    const violations: SchemaViolation[] = [];
    const subject = opts.entity_type ?? opts.relation_type ?? "record";

    for (const [propName, spec] of Object.entries(specs)) {
      const val = props[propName];
      if (val === undefined || val === null) {
        if (spec.required) {
          violations.push({
            code: "missing_required_property",
            message: `${subject} is missing required property '${propName}'`,
            field: propName,
            entity_type: opts.entity_type,
            relation_type: opts.relation_type,
            severity: opts.severity,
          });
        }
        continue;
      }

      const ptype = spec.type ?? "any";
      if (!VALID_PROP_TYPES.has(ptype) || !matchesType(val, ptype)) {
        violations.push({
          code: "invalid_property_type",
          message: `${subject}.${propName} expected type '${ptype}', got ${typeof val}`,
          field: propName,
          entity_type: opts.entity_type,
          relation_type: opts.relation_type,
          severity: opts.severity,
        });
        continue;
      }

      if (spec.enum !== undefined && !spec.enum.includes(val)) {
        violations.push({
          code: "invalid_enum_value",
          message: `${subject}.${propName} value ${JSON.stringify(val)} not in allowed enum`,
          field: propName,
          entity_type: opts.entity_type,
          relation_type: opts.relation_type,
          severity: opts.severity,
        });
      }

      if (typeof val === "number") {
        if (spec.min_value !== undefined && val < spec.min_value) {
          violations.push({
            code: "value_below_min",
            message: `${subject}.${propName} value ${val} is below minimum ${spec.min_value}`,
            field: propName,
            entity_type: opts.entity_type,
            relation_type: opts.relation_type,
            severity: opts.severity,
          });
        }
        if (spec.max_value !== undefined && val > spec.max_value) {
          violations.push({
            code: "value_above_max",
            message: `${subject}.${propName} value ${val} exceeds maximum ${spec.max_value}`,
            field: propName,
            entity_type: opts.entity_type,
            relation_type: opts.relation_type,
            severity: opts.severity,
          });
        }
      }
    }

    if (!allowExtra) {
      for (const key of Object.keys(props)) {
        if (!(key in specs)) {
          violations.push({
            code: "unknown_property",
            message: `${subject} has undeclared property '${key}'`,
            field: key,
            entity_type: opts.entity_type,
            relation_type: opts.relation_type,
            severity: opts.severity,
          });
        }
      }
    }

    return violations;
  }

  validateEntity(
    entityType: string,
    properties?: Record<string, unknown>,
    mode?: ValidationMode,
  ): SchemaViolation[] {
    const activeMode = mode ?? this.mode;
    if (activeMode === "off") return [];
    const severity: "warn" | "error" = activeMode === "strict" ? "error" : "warn";
    const canonical = this.canonicalizeEntityType(entityType);
    const spec = this.entity_types[canonical];
    const violations: SchemaViolation[] = [];

    if (!spec) {
      if (!this.allow_unknown_types) {
        violations.push({
          code: "unknown_entity_type",
          message: `Unknown entity type '${entityType}'`,
          field: "type",
          entity_type: entityType,
          severity,
        });
      }
    } else {
      violations.push(
        ...this._validateProperties(
          properties,
          spec.properties ?? {},
          spec.allow_extra_properties ?? true,
          { entity_type: canonical, severity },
        ),
      );
    }

    if (activeMode === "strict" && violations.length > 0) {
      const first = violations[0];
      throw new ValidationError(first?.message ?? "Schema violation", {
        code: "schema_violation",
        field: first?.field,
        hint: "Conform entity type/properties to the active schema or lower schema mode.",
      });
    }
    return violations;
  }

  validateRelation(
    relType: string,
    fromType?: string,
    toType?: string,
    properties?: Record<string, unknown>,
    mode?: ValidationMode,
  ): SchemaViolation[] {
    const activeMode = mode ?? this.mode;
    if (activeMode === "off") return [];
    const severity: "warn" | "error" = activeMode === "strict" ? "error" : "warn";
    const canonical = this.canonicalizeRelationType(relType);
    const spec = this.relation_types[canonical];
    const violations: SchemaViolation[] = [];

    if (!spec) {
      if (!this.allow_unknown_types) {
        violations.push({
          code: "unknown_relation_type",
          message: `Unknown relation type '${relType}'`,
          field: "type",
          relation_type: relType,
          severity,
        });
      }
    } else {
      if (spec.from_types && spec.from_types.length > 0 && fromType !== undefined) {
        const canonFrom = this.canonicalizeEntityType(fromType);
        const allowed = new Set(spec.from_types.map((t) => this.canonicalizeEntityType(t)));
        if (!allowed.has(canonFrom)) {
          violations.push({
            code: "invalid_from_type",
            message: `Relation '${canonical}' does not allow source entity type '${fromType}'`,
            field: "from_entity",
            relation_type: canonical,
            severity,
          });
        }
      }
      if (spec.to_types && spec.to_types.length > 0 && toType !== undefined) {
        const canonTo = this.canonicalizeEntityType(toType);
        const allowed = new Set(spec.to_types.map((t) => this.canonicalizeEntityType(t)));
        if (!allowed.has(canonTo)) {
          violations.push({
            code: "invalid_to_type",
            message: `Relation '${canonical}' does not allow target entity type '${toType}'`,
            field: "to_entity",
            relation_type: canonical,
            severity,
          });
        }
      }
      violations.push(
        ...this._validateProperties(
          properties,
          spec.properties ?? {},
          spec.allow_extra_properties ?? true,
          { relation_type: canonical, severity },
        ),
      );
    }

    if (activeMode === "strict" && violations.length > 0) {
      const first = violations[0];
      throw new ValidationError(first?.message ?? "Schema violation", {
        code: "schema_violation",
        field: first?.field,
        hint: "Conform relation type/endpoints/properties to the active schema or lower schema mode.",
      });
    }
    return violations;
  }

  toDict(): Record<string, unknown> {
    return {
      version: this.version,
      name: this.name,
      description: this.description,
      mode: this.mode,
      allow_unknown_types: this.allow_unknown_types,
      metadata: { ...this.metadata },
      entity_types: structuredClone(this.entity_types),
      relation_types: structuredClone(this.relation_types),
    };
  }

  static fromDict(data: Record<string, unknown>): Schema {
    return new Schema({
      version: Number(data.version ?? 1),
      name: (data.name as string | null) ?? null,
      description: (data.description as string | null) ?? null,
      mode: (data.mode as ValidationMode) ?? "warn",
      allow_unknown_types: Boolean(data.allow_unknown_types ?? true),
      metadata: (data.metadata as Record<string, unknown>) ?? {},
      entity_types: (data.entity_types as Record<string, EntityTypeSpec>) ?? {},
      relation_types: (data.relation_types as Record<string, RelationTypeSpec>) ?? {},
    });
  }

  static fromTables(
    tables: readonly TableSpec[],
    opts?: {
      name?: string;
      version?: number;
      mode?: ValidationMode;
      allow_unknown_types?: boolean;
    },
  ): Schema {
    return draftSchemaFromTables(tables, opts);
  }
}

export function draftSchemaFromTables(
  tables: readonly TableSpec[],
  opts?: { name?: string; version?: number; mode?: ValidationMode; allow_unknown_types?: boolean },
): Schema {
  const entityTypes: Record<string, EntityTypeSpec> = {};
  const relationTypes: Record<string, RelationTypeSpec> = {};
  const tableNames = new Set(tables.map((t) => t.name));

  for (const table of tables) {
    const fks = table.foreign_keys ?? [];
    const cols = table.columns ?? [];
    const fkCols = new Set(fks.map((fk) => fk.column));
    const nonKeyCols = cols.filter((c) => !fkCols.has(c.name) && !c.primary_key);

    if (fks.length === 2 && nonKeyCols.length === 0) {
      const [fkA, fkB] = fks;
      if (fkA && fkB) {
        const relName = toUpperSnake(table.name);
        relationTypes[relName] = {
          name: relName,
          description: table.description ?? `Many-to-many relation from join table ${table.name}`,
          from_types: [fkA.ref_table],
          to_types: [fkB.ref_table],
          mappings: {
            join_table: table.name,
            from_column: fkA.column,
            to_column: fkB.column,
          },
        };
      }
      continue;
    }

    const props: Record<string, PropertySpec> = {};
    for (const col of cols) {
      props[col.name] = {
        name: col.name,
        type: mapSqlType(col.type ?? "string"),
        required: !(col.nullable ?? true) && !(col.primary_key ?? false),
        description: col.description ?? null,
      };
    }
    entityTypes[table.name] = {
      name: table.name,
      description: table.description ?? null,
      properties: props,
      mappings: { table: table.name },
    };

    for (const fk of fks) {
      let relName: string;
      if (fk.relation_name) {
        relName = toUpperSnake(fk.relation_name);
      } else if (!tableNames.has(fk.ref_table)) {
        relName = `REFERENCES_${toUpperSnake(fk.ref_table)}`;
      } else {
        relName = `HAS_${toUpperSnake(fk.ref_table)}`;
      }
      const existing = relationTypes[relName];
      if (
        existing &&
        (existing.from_types?.[0] !== table.name || existing.to_types?.[0] !== fk.ref_table)
      ) {
        relName = `${toUpperSnake(table.name)}_${relName}`;
      }
      relationTypes[relName] = {
        name: relName,
        description: `Foreign key ${table.name}.${fk.column} -> ${fk.ref_table}.${fk.ref_column ?? "id"}`,
        from_types: [table.name],
        to_types: [fk.ref_table],
        max_count: 1,
        mappings: {
          table: table.name,
          column: fk.column,
          ref_table: fk.ref_table,
          ref_column: fk.ref_column ?? "id",
        },
      };
    }
  }

  return new Schema({
    version: opts?.version ?? 1,
    name: opts?.name ?? null,
    entity_types: entityTypes,
    relation_types: relationTypes,
    mode: opts?.mode ?? "warn",
    allow_unknown_types: opts?.allow_unknown_types ?? false,
  });
}

export function checkSchemaVersion(storedVersion: number | null, incomingVersion: number): void {
  if (storedVersion !== null && incomingVersion < storedVersion) {
    throw new ConflictError(
      "schema",
      String(incomingVersion),
      `Incoming schema version ${incomingVersion} is older than stored version ${storedVersion}`,
      {
        code: "schema_outdated",
        field: "version",
      },
    );
  }
}

export async function loadSchema(store: GraphPrimitives, ns: string): Promise<Schema | null> {
  const node = await store.getNode(ns, SCHEMA_NODE_LABEL, SCHEMA_NODE_ID);
  if (!node || typeof node !== "object") return null;
  const raw = (node as Record<string, unknown>).schema;
  if (!raw || typeof raw !== "object") return null;
  return Schema.fromDict(raw as Record<string, unknown>);
}

export async function saveSchema(
  store: GraphPrimitives,
  ns: string,
  schema: Schema,
): Promise<Schema> {
  const existing = await loadSchema(store, ns);
  checkSchemaVersion(existing ? existing.version : null, schema.version);
  await store.upsertNode(ns, SCHEMA_NODE_LABEL, SCHEMA_NODE_ID, {
    id: SCHEMA_NODE_ID,
    version: schema.version,
    schema: schema.toDict(),
  });
  return schema;
}
