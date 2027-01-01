/**
 * Typed-schema GSQL DDL and loading-job projection exporter (TypeScript SDK).
 *
 * Matches Python `tigermem._export_tg_schema` output structure.
 */

const GSQL_RESERVED = new Set([
  "ACCUM",
  "ALL",
  "AND",
  "ANY",
  "AS",
  "ASC",
  "BAG",
  "BOOL",
  "BOTH",
  "BREAK",
  "BY",
  "CASE",
  "CATCH",
  "CLEAR",
  "COMPRESS",
  "CONST",
  "CONTINUE",
  "CREATE",
  "DATETIME",
  "DEFAULT",
  "DELETE",
  "DESC",
  "DIRECTED",
  "DISCRIMINATOR",
  "DISTRIBUTED",
  "DO",
  "DOUBLE",
  "DROP",
  "EDGE",
  "ELSE",
  "END",
  "EXCEPTION",
  "FALSE",
  "FILE",
  "FLOAT",
  "FOR",
  "FROM",
  "GLOBAL",
  "GRAPH",
  "GROUP",
  "HAVING",
  "IF",
  "IN",
  "INSERT",
  "INT",
  "INTO",
  "IS",
  "JOB",
  "JSONARRAY",
  "JSONOBJECT",
  "LIMIT",
  "LIST",
  "LOAD",
  "LOADING",
  "MAP",
  "MATCH",
  "NOT",
  "NULL",
  "OFFSET",
  "OR",
  "ORDER",
  "POST",
  "PRIMARY_ID",
  "PRINT",
  "QUERY",
  "REPLACE",
  "RETURN",
  "REVERSE_EDGE",
  "SELECT",
  "SET",
  "SRC",
  "STRING",
  "TAG",
  "TGT",
  "THEN",
  "TO",
  "TRUE",
  "TRY",
  "TUPLE",
  "TYPEDEF",
  "UINT",
  "UNION",
  "USE",
  "VALUES",
  "VERTEX",
  "WHERE",
  "WHILE",
  "WITH",
]);

const TYPE_MAP: Record<string, string> = {
  str: "STRING",
  string: "STRING",
  text: "STRING",
  url: "STRING",
  email: "STRING",
  id: "STRING",
  int: "INT",
  integer: "INT",
  long: "INT",
  float: "DOUBLE",
  double: "DOUBLE",
  number: "DOUBLE",
  decimal: "DOUBLE",
  bool: "BOOL",
  boolean: "BOOL",
  date: "DATETIME",
  datetime: "DATETIME",
  timestamp: "DATETIME",
  list: "LIST<STRING>",
  array: "LIST<STRING>",
  set: "SET<STRING>",
  dict: "STRING",
  json: "STRING",
  object: "STRING",
  any: "STRING",
};

export interface TBoxEntitySpec {
  description?: string;
  properties?: Record<string, string | { type?: string }>;
}

export interface TBoxRelationSpec {
  description?: string;
  from_types?: string[];
  to_types?: string[];
  fromTypes?: string[];
  toTypes?: string[];
  properties?: Record<string, string | { type?: string }>;
}

export interface TBoxOntology {
  entity_types?: Record<string, TBoxEntitySpec>;
  entityTypes?: Record<string, TBoxEntitySpec>;
  relation_types?: Record<string, TBoxRelationSpec>;
  relationTypes?: Record<string, TBoxRelationSpec>;
}

export interface ExportTypedSchemaOptions {
  graphName?: string;
  jobName?: string;
  vectorDim?: number;
  includeReverseEdges?: boolean;
}

export interface ExportedTGSchema {
  graphName: string;
  schemaDdl: string;
  loadingJobDdl: string;
  vectorDdl?: string;
  combinedGsql: string;
}

function sanitizeIdent(raw: string, prefix = "TM_", upper = false): string {
  let cleaned = raw
    .trim()
    .replace(/[^A-Za-z0-9_]+/g, "_")
    .replace(/^_+|_+$/g, "");
  if (!cleaned) {
    cleaned = "Type";
  }
  if (/^\d/.test(cleaned)) {
    cleaned = `${prefix}${cleaned}`;
  }
  if (upper) {
    cleaned = cleaned.toUpperCase();
  }
  if (GSQL_RESERVED.has(cleaned.toUpperCase())) {
    cleaned = `${prefix}${cleaned}`;
  }
  return cleaned;
}

function pascalName(raw: string): string {
  const parts = raw
    .trim()
    .split(/[^A-Za-z0-9]+/)
    .filter(Boolean);
  if (parts.length === 0) {
    return "TMType";
  }
  let joined = parts.map((p) => (p[0] ?? "").toUpperCase() + p.slice(1)).join("");
  if (/^\d/.test(joined)) {
    joined = `TM${joined}`;
  }
  if (GSQL_RESERVED.has(joined.toUpperCase())) {
    joined = `TM${joined}`;
  }
  return joined;
}

export function mapPropertyType(rawType: string | { type?: string }): string {
  if (typeof rawType === "object" && rawType !== null) {
    return mapPropertyType(rawType.type ?? "string");
  }
  const key = String(rawType).trim().toLowerCase();
  const mapped = TYPE_MAP[key];
  if (mapped !== undefined) {
    return mapped;
  }
  if (key.startsWith("list<") || key.startsWith("set<") || key.startsWith("map<")) {
    return key.toUpperCase();
  }
  return "STRING";
}

export function exportTypedSchema(
  tbox: TBoxOntology,
  options: ExportTypedSchemaOptions = {},
): ExportedTGSchema {
  const graphName = sanitizeIdent(options.graphName ?? "TigerMemTyped", "G_");
  const jobName = sanitizeIdent(options.jobName ?? "load_tigermem_projection", "job_");
  const includeReverseEdges = options.includeReverseEdges ?? true;

  const rawEntities = tbox.entity_types ?? tbox.entityTypes ?? {};
  const rawRelations = tbox.relation_types ?? tbox.relationTypes ?? {};

  const vertices = new Map<
    string,
    { name: string; gsqlName: string; props: Record<string, string>; description: string }
  >();
  for (const name of Object.keys(rawEntities).sort()) {
    const spec = rawEntities[name] ?? {};
    const props: Record<string, string> = {};
    for (const [pk, pv] of Object.entries(spec.properties ?? {}).sort(([a], [b]) =>
      a.localeCompare(b),
    )) {
      props[sanitizeIdent(pk, "prop_")] = mapPropertyType(pv);
    }
    vertices.set(name, {
      name,
      gsqlName: pascalName(name),
      props,
      description: spec.description ?? "",
    });
  }

  const allVertexNames = Array.from(vertices.values())
    .map((v) => v.gsqlName)
    .sort();
  if (allVertexNames.length === 0) {
    vertices.set("*", { name: "*", gsqlName: "TMEntity", props: {}, description: "" });
    allVertexNames.push("TMEntity");
  }

  const resolveVertex = (raw: string): string => {
    const existing = vertices.get(raw);
    if (existing) return existing.gsqlName;
    const candidate = pascalName(raw);
    if (!allVertexNames.includes(candidate)) {
      vertices.set(raw, {
        name: raw,
        gsqlName: candidate,
        props: {},
        description: `Auto-projected endpoint vertex for ${raw}`,
      });
      allVertexNames.push(candidate);
    }
    return candidate;
  };

  interface EdgeRec {
    name: string;
    gsqlName: string;
    from: string[];
    to: string[];
    props: Record<string, string>;
    description: string;
  }

  const edges: EdgeRec[] = [];
  for (const relName of Object.keys(rawRelations).sort()) {
    const spec = rawRelations[relName] ?? {};
    const fromRaw = spec.from_types ?? spec.fromTypes ?? ["*"];
    const toRaw = spec.to_types ?? spec.toTypes ?? ["*"];
    const fromSet = new Set<string>();
    const toSet = new Set<string>();
    for (const f of fromRaw) {
      if (f === "*") {
        for (const v of allVertexNames) fromSet.add(v);
      } else {
        fromSet.add(resolveVertex(f));
      }
    }
    for (const t of toRaw) {
      if (t === "*") {
        for (const v of allVertexNames) toSet.add(v);
      } else {
        toSet.add(resolveVertex(t));
      }
    }
    const props: Record<string, string> = {};
    for (const [pk, pv] of Object.entries(spec.properties ?? {}).sort(([a], [b]) =>
      a.localeCompare(b),
    )) {
      props[sanitizeIdent(pk, "prop_")] = mapPropertyType(pv);
    }
    edges.push({
      name: relName,
      gsqlName: sanitizeIdent(relName, "REL_", true),
      from: Array.from(fromSet),
      to: Array.from(toSet),
      props,
      description: spec.description ?? "",
    });
  }

  const sortedVertices = Array.from(vertices.values()).sort((a, b) =>
    a.gsqlName.localeCompare(b.gsqlName),
  );
  const ddlLines: string[] = [
    `// Generated by TigerMem typed-schema exporter for graph '${graphName}'.`,
    "// Projection target for GraphStudio / BI exploration; core SDK writes stay on TMNode/TMEdge.",
    "",
  ];

  const reservedV = new Set(["node_id", "ns", "name", "aliases", "doc"]);
  for (const v of sortedVertices) {
    if (v.description) ddlLines.push(`// ${v.description}`);
    const attrs = [
      "  PRIMARY_ID node_id STRING",
      "  ns STRING",
      "  name STRING",
      "  aliases LIST<STRING>",
      "  doc STRING",
    ];
    for (const [pk, pt] of Object.entries(v.props)) {
      if (!reservedV.has(pk)) attrs.push(`  ${pk} ${pt}`);
    }
    ddlLines.push(`CREATE VERTEX ${v.gsqlName} (`);
    ddlLines.push(attrs.join(",\n"));
    ddlLines.push(') WITH primary_id_as_attribute="true";');
    ddlLines.push("");
  }

  const reservedE = new Set([
    "edge_key",
    "ns",
    "edge_id",
    "revision",
    "is_current",
    "valid_from",
    "valid_to",
    "known_at",
    "doc",
  ]);
  for (const e of edges) {
    if (e.description) ddlLines.push(`// ${e.description}`);
    const pairs: string[] = [];
    for (const fv of e.from) {
      for (const tv of e.to) {
        pairs.push(`FROM ${fv}, TO ${tv}`);
      }
    }
    ddlLines.push(`CREATE DIRECTED EDGE ${e.gsqlName} (${pairs.join(" | ")},`);
    const attrs = [
      "  DISCRIMINATOR (edge_key STRING)",
      "  ns STRING",
      "  edge_id STRING",
      "  revision INT",
      "  is_current BOOL",
      "  valid_from STRING",
      "  valid_to STRING",
      "  known_at STRING",
      "  doc STRING",
    ];
    for (const [pk, pt] of Object.entries(e.props)) {
      if (!reservedE.has(pk)) attrs.push(`  ${pk} ${pt}`);
    }
    ddlLines.push(attrs.join(",\n"));
    ddlLines.push(includeReverseEdges ? `) WITH REVERSE_EDGE="rev_${e.gsqlName}";` : ");");
    ddlLines.push("");
  }

  const members = [...sortedVertices.map((v) => v.gsqlName), ...edges.map((e) => e.gsqlName)];
  ddlLines.push(`CREATE GRAPH ${graphName} (${members.join(", ")});`);

  let vectorDdl: string | undefined;
  if (options.vectorDim !== undefined) {
    if (!Number.isInteger(options.vectorDim) || options.vectorDim <= 0) {
      throw new Error("vectorDim must be a positive integer.");
    }
    const vecLines = [
      `// Opt-in TigerVector HNSW index definitions (dimension=${options.vectorDim}).`,
      `USE GRAPH ${graphName}`,
      "BEGIN",
      `CREATE SCHEMA_CHANGE JOB add_tigermem_vectors FOR GRAPH ${graphName} {`,
      ...sortedVertices.map(
        (v) =>
          `  ALTER VERTEX ${v.gsqlName} ADD EMBEDDING embedding (DIMENSION=${options.vectorDim}, INDEX_TYPE="HNSW", METRIC="COSINE");`,
      ),
      "}",
      "END",
      "RUN SCHEMA_CHANGE JOB add_tigermem_vectors;",
    ];
    vectorDdl = vecLines.join("\n");
  }

  const jobLines: string[] = [
    `// Loading job projecting generic TMNode/TMEdge JSONL/CSV exports into '${graphName}'.`,
    `USE GRAPH ${graphName}`,
    `CREATE LOADING JOB ${jobName} FOR GRAPH ${graphName} {`,
    "  DEFINE FILENAME nodes_file;",
    "  DEFINE FILENAME edges_file;",
  ];
  for (const v of sortedVertices) {
    jobLines.push(
      `  LOAD nodes_file TO VERTEX ${v.gsqlName} VALUES ($"node_id", $"ns", $"name", $"aliases", $"doc") WHERE $"entity_type" == "${v.name}" USING JSON_FILE="true";`,
    );
  }
  for (const e of edges) {
    for (const fv of e.from) {
      for (const tv of e.to) {
        jobLines.push(
          `  LOAD edges_file TO EDGE ${e.gsqlName} VALUES ($"from_id" ${fv}, $"to_id" ${tv}, $"edge_key", $"ns", $"edge_id", $"revision", $"is_current", $"valid_from", $"valid_to", $"known_at", $"doc") WHERE $"edge_type" == "${e.name}" AND $"from_type" == "${fv}" AND $"to_type" == "${tv}" USING JSON_FILE="true";`,
        );
      }
    }
  }
  jobLines.push("}");

  const schemaDdl = ddlLines.join("\n");
  const loadingJobDdl = jobLines.join("\n");
  const combinedParts = [schemaDdl];
  if (vectorDdl) combinedParts.push(vectorDdl);
  combinedParts.push(loadingJobDdl);

  return {
    graphName,
    schemaDdl,
    loadingJobDdl,
    ...(vectorDdl !== undefined ? { vectorDdl } : {}),
    combinedGsql: `${combinedParts.join("\n\n")}\n`,
  };
}
