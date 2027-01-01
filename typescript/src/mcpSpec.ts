/**
 * MCP tool specifications, option descriptions, JSON schemas, and ToolError model.
 */

export type ToolAccess = "read" | "write";

export const ERROR_HINTS: Record<string, string> = {
  validation_error:
    "Check argument names, types, and required fields against tools/list inputSchema.",
  not_found: "Verify the record ID and namespace exist using list_* or find_entities.",
  conflict: "A conflicting record or revision already exists; inspect versions before retrying.",
  read_only_query:
    "run_cypher only allows read-only queries (MATCH/RETURN/WITH/WHERE). Remove mutating clauses.",
  write_disabled:
    "Write tools are disabled on this MCP server. Restart with '--tools write' to enable mutations.",
  store_closed:
    "The backing store connection is closed. Reinitialize the server or create a new client.",
  store_auth_failed:
    "Verify TIGERMEM_TG_TOKEN or TIGERMEM_TG_SECRET credentials for Savanna Cloud.",
  store_not_started:
    "TigerGraph Savanna workgroup appears paused or starting up. Resume it and retry.",
  database_not_found:
    "Verify TIGERMEM_TG_GRAPH matches an existing graph on the target TigerGraph host.",
  transient_error: "Temporary backend error. Retry with exponential backoff.",
  tool_not_found: "Use tools/list to inspect the available tools for this server mode.",
  internal_error: "Inspect server stderr logs for details; credentials are redacted automatically.",
};

export interface ToolErrorPayload {
  error: string;
  error_type: string;
  code: string;
  field: string | null;
  hint: string | null;
  retryable: boolean;
  tool: string;
}

export interface ToolSpec {
  name: string;
  description: string;
  access: ToolAccess;
  inputSchema: Record<string, unknown>;
  outputSchema: Record<string, unknown>;
}

export function toMcpToolDict(spec: ToolSpec): Record<string, unknown> {
  return {
    name: spec.name,
    description: spec.description,
    inputSchema: spec.inputSchema,
    outputSchema: spec.outputSchema,
    annotations: {
      readOnlyHint: spec.access === "read",
      destructiveHint: spec.access === "write",
    },
  };
}

function objSchema(
  properties: Record<string, unknown>,
  required?: string[],
): Record<string, unknown> {
  const schema: Record<string, unknown> = {
    type: "object",
    properties,
    additionalProperties: false,
  };
  if (required && required.length > 0) {
    schema.required = required;
  }
  return schema;
}

function listOutput(itemDesc = "Result record."): Record<string, unknown> {
  return objSchema(
    {
      items: { type: "array", items: { type: "object", description: itemDesc } },
      count: { type: "integer" },
      next_cursor: { type: ["string", "null"] },
    },
    ["items", "count"],
  );
}

function recordOutput(description = "Record object."): Record<string, unknown> {
  return objSchema({ record: { type: ["object", "null"], description } }, ["record"]);
}

const NS_PROP = { type: "string", description: "Optional namespace override." };
const LIMIT_PROP = {
  type: "integer",
  minimum: 1,
  maximum: 1000,
  description: "Maximum number of items to return.",
};
const CURSOR_PROP = { type: "string", description: "Pagination cursor from a previous call." };
const ID_PROP = { type: "string", description: "Canonical record ID." };

export const READ_TOOLS: readonly ToolSpec[] = [
  {
    name: "retrieve",
    description: "Retrieve relevant source passages and graph facts for a natural-language query.",
    access: "read",
    inputSchema: objSchema(
      {
        query: { type: "string", description: "Question or topic to retrieve context for." },
        namespace: NS_PROP,
        depth: { type: "integer", minimum: 0, maximum: 6, description: "Graph traversal depth." },
        max_nodes: { type: "integer", minimum: 1, maximum: 500, description: "Max nodes visited." },
        budget_tokens: {
          type: "integer",
          minimum: 64,
          description: "Token budget for packed context.",
        },
        as_of: { type: "string", description: "ISO timestamp for valid-time snapshot." },
        known_at: { type: "string", description: "ISO timestamp for system-time snapshot." },
        types: { type: "array", items: { type: "string" }, description: "Entity type filter." },
        relation_types: {
          type: "array",
          items: { type: "string" },
          description: "Relation type filter.",
        },
        include_invalidated: { type: "boolean", description: "Include retired/superseded facts." },
        explain: { type: "boolean", description: "Include score breakdown." },
      },
      ["query"],
    ),
    outputSchema: objSchema(
      {
        context: { type: "string" },
        passages: { type: "array", items: { type: "object" } },
        facts: { type: "array", items: { type: "object" } },
        tiers: { type: "object" },
      },
      ["context"],
    ),
  },
  {
    name: "search",
    description: "Search entities and/or source passages by ranked lexical similarity.",
    access: "read",
    inputSchema: objSchema(
      {
        query: { type: "string", description: "Search query text." },
        namespace: NS_PROP,
        limit: LIMIT_PROP,
        types: { type: "array", items: { type: "string" } },
      },
      ["query"],
    ),
    outputSchema: listOutput("Ranked search hit."),
  },
  {
    name: "neighbors",
    description: "List adjacent entities and connecting relations for an entity ID.",
    access: "read",
    inputSchema: objSchema(
      {
        entity_id: ID_PROP,
        namespace: NS_PROP,
        direction: { type: "string", enum: ["in", "out", "both"] },
        limit: LIMIT_PROP,
        relation_types: { type: "array", items: { type: "string" } },
      },
      ["entity_id"],
    ),
    outputSchema: listOutput("Neighbor entry."),
  },
  {
    name: "graph_diff",
    description: "Summarize facts added, updated, or retired within a time window.",
    access: "read",
    inputSchema: objSchema({
      since: { type: "string" },
      until: { type: "string" },
      entity: { type: "string" },
      timeline: { type: "boolean" },
      limit: LIMIT_PROP,
      namespace: NS_PROP,
    }),
    outputSchema: objSchema(
      {
        added: { type: "array", items: { type: "object" } },
        updated: { type: "array", items: { type: "object" } },
        retired: { type: "array", items: { type: "object" } },
      },
      ["added", "updated", "retired"],
    ),
  },
  {
    name: "check_answerable",
    description:
      "Check whether the graph has ontology term coverage and connectivity to answer a question.",
    access: "read",
    inputSchema: objSchema(
      {
        question: { type: "string" },
        terms: { type: "array", items: { type: "string" } },
        depth: { type: "integer", minimum: 0, maximum: 6 },
        namespace: NS_PROP,
      },
      ["question"],
    ),
    outputSchema: objSchema(
      {
        answerable: { type: "boolean" },
        matched_terms: { type: "array", items: { type: "string" } },
        missing_terms: { type: "array", items: { type: "string" } },
        reason: { type: "string" },
      },
      ["answerable"],
    ),
  },
  {
    name: "check_citations",
    description: "Verify [n] citation markers in an answer against retrieved evidence records.",
    access: "read",
    inputSchema: objSchema(
      {
        answer: { type: "string" },
        evidence: { type: "array", items: { type: "object" } },
        namespace: NS_PROP,
      },
      ["answer"],
    ),
    outputSchema: objSchema(
      {
        valid: { type: "boolean" },
        cited: { type: "array", items: { type: "integer" } },
        invalid: { type: "array", items: { type: "integer" } },
        uncited: { type: "array", items: { type: "integer" } },
      },
      ["valid"],
    ),
  },
  {
    name: "get_entity",
    description: "Fetch a single entity by canonical ID.",
    access: "read",
    inputSchema: objSchema({ id: ID_PROP, namespace: NS_PROP }, ["id"]),
    outputSchema: recordOutput("Entity record."),
  },
  {
    name: "list_entities",
    description: "List entities with optional type filter and pagination.",
    access: "read",
    inputSchema: objSchema({
      type: { type: "string" },
      limit: LIMIT_PROP,
      cursor: CURSOR_PROP,
      namespace: NS_PROP,
    }),
    outputSchema: listOutput("Entity record."),
  },
  {
    name: "find_entities",
    description: "Find entities matching a name or alias (exact and optional fuzzy matching).",
    access: "read",
    inputSchema: objSchema(
      {
        query: { type: "string" },
        type: { type: "string" },
        limit: LIMIT_PROP,
        namespace: NS_PROP,
      },
      ["query"],
    ),
    outputSchema: listOutput("Matching entity."),
  },
  {
    name: "get_relation",
    description: "Fetch the current revision of a relation by ID.",
    access: "read",
    inputSchema: objSchema({ id: ID_PROP, namespace: NS_PROP }, ["id"]),
    outputSchema: recordOutput("Relation record."),
  },
  {
    name: "list_relations",
    description: "List relations with optional endpoint and type filters.",
    access: "read",
    inputSchema: objSchema({
      type: { type: "string" },
      from_entity: { type: "string" },
      to_entity: { type: "string" },
      limit: LIMIT_PROP,
      cursor: CURSOR_PROP,
      namespace: NS_PROP,
    }),
    outputSchema: listOutput("Relation record."),
  },
  {
    name: "get_preference",
    description: "Fetch a preference record by ID.",
    access: "read",
    inputSchema: objSchema({ id: ID_PROP, namespace: NS_PROP }, ["id"]),
    outputSchema: recordOutput("Preference record."),
  },
  {
    name: "list_preferences",
    description: "List preferences with optional subject filter.",
    access: "read",
    inputSchema: objSchema({
      subject_entity: { type: "string" },
      limit: LIMIT_PROP,
      cursor: CURSOR_PROP,
      namespace: NS_PROP,
    }),
    outputSchema: listOutput("Preference record."),
  },
  {
    name: "get_decision",
    description: "Fetch a decision trace record by ID.",
    access: "read",
    inputSchema: objSchema({ id: ID_PROP, namespace: NS_PROP }, ["id"]),
    outputSchema: recordOutput("DecisionTrace record."),
  },
  {
    name: "list_decisions",
    description: "List decision traces with optional actor/status filters.",
    access: "read",
    inputSchema: objSchema({
      actor_entity: { type: "string" },
      status: { type: "string" },
      limit: LIMIT_PROP,
      cursor: CURSOR_PROP,
      namespace: NS_PROP,
    }),
    outputSchema: listOutput("DecisionTrace record."),
  },
  {
    name: "list_sources",
    description: "List ingested sources and their latest version metadata.",
    access: "read",
    inputSchema: objSchema({ limit: LIMIT_PROP, cursor: CURSOR_PROP, namespace: NS_PROP }),
    outputSchema: listOutput("SourceInfo record."),
  },
  {
    name: "run_cypher",
    description: "Execute a read-only openCypher query guarded against mutations.",
    access: "read",
    inputSchema: objSchema(
      {
        query: { type: "string", description: "Read-only openCypher query." },
        params: { type: "object" },
        max_rows: { type: "integer", minimum: 1, maximum: 10000 },
        timeout: { type: "number", exclusiveMinimum: 0 },
        namespace: NS_PROP,
      },
      ["query"],
    ),
    outputSchema: objSchema(
      {
        rows: { type: "array", items: { type: "object" } },
        count: { type: "integer" },
        truncated: { type: "boolean" },
      },
      ["rows", "count"],
    ),
  },
];

export const WRITE_TOOLS: readonly ToolSpec[] = [
  {
    name: "insert_text",
    description:
      "Ingest unstructured text, extracting entities, relations, preferences, and decisions.",
    access: "write",
    inputSchema: objSchema(
      {
        text: { type: "string" },
        source_id: { type: "string" },
        event_time: { type: "string" },
        chunking: { type: "string", enum: ["tokens", "markdown"] },
        force: { type: "boolean" },
        replace_source: { type: "boolean" },
        namespace: NS_PROP,
      },
      ["text", "source_id"],
    ),
    outputSchema: objSchema({
      source_version_id: { type: ["string", "null"] },
      warnings: { type: "array", items: { type: "object" } },
      tiers: { type: "object" },
      source_diff: { type: ["object", "null"] },
    }),
  },
  {
    name: "insert_facts",
    description:
      "Insert structured entities, relations, preferences, decisions, and evidence directly.",
    access: "write",
    inputSchema: objSchema({
      entities: { type: "array", items: { type: "object" } },
      relations: { type: "array", items: { type: "object" } },
      preferences: { type: "array", items: { type: "object" } },
      decisions: { type: "array", items: { type: "object" } },
      evidence: { type: "array", items: { type: "object" } },
      placeholders: { type: "boolean" },
      namespace: NS_PROP,
    }),
    outputSchema: objSchema({
      entities_written: { type: "integer" },
      relations_written: { type: "integer" },
      warnings: { type: "array", items: { type: "object" } },
    }),
  },
  {
    name: "create_entity",
    description: "Create or upsert an entity record.",
    access: "write",
    inputSchema: objSchema(
      {
        type: { type: "string" },
        name: { type: "string" },
        aliases: { type: "array", items: { type: "string" } },
        properties: { type: "object" },
        namespace: NS_PROP,
      },
      ["type", "name"],
    ),
    outputSchema: recordOutput("Created entity."),
  },
  {
    name: "delete_entity",
    description: "Delete an entity by ID.",
    access: "write",
    inputSchema: objSchema({ id: ID_PROP, namespace: NS_PROP }, ["id"]),
    outputSchema: objSchema({ deleted: { type: "boolean" }, id: { type: "string" } }, ["deleted"]),
  },
  {
    name: "merge_entities",
    description: "Merge an absorbed entity into a survivor entity, rewriting incident edges.",
    access: "write",
    inputSchema: objSchema(
      {
        survivor_id: { type: "string" },
        absorbed_id: { type: "string" },
        actor: { type: "string" },
        note: { type: "string" },
        namespace: NS_PROP,
      },
      ["survivor_id", "absorbed_id"],
    ),
    outputSchema: recordOutput("MergeRecord."),
  },
  {
    name: "unmerge_entities",
    description: "Revert a previous entity merge using its merge ID.",
    access: "write",
    inputSchema: objSchema({ merge_id: { type: "string" }, namespace: NS_PROP }, ["merge_id"]),
    outputSchema: objSchema({ unmerged: { type: "boolean" } }, ["unmerged"]),
  },
  {
    name: "create_relation",
    description: "Create a versioned relation between two entities.",
    access: "write",
    inputSchema: objSchema(
      {
        from_entity: { type: "string" },
        type: { type: "string" },
        to_entity: { type: "string" },
        properties: { type: "object" },
        event_time: { type: "string" },
        namespace: NS_PROP,
      },
      ["from_entity", "type", "to_entity"],
    ),
    outputSchema: recordOutput("Created relation."),
  },
  {
    name: "end_relation",
    description: "Retire the current revision of a relation as of a given timestamp.",
    access: "write",
    inputSchema: objSchema({ id: ID_PROP, at: { type: "string" }, namespace: NS_PROP }, ["id"]),
    outputSchema: recordOutput("Retired relation."),
  },
  {
    name: "delete_relation",
    description: "Delete a relation by ID.",
    access: "write",
    inputSchema: objSchema({ id: ID_PROP, namespace: NS_PROP }, ["id"]),
    outputSchema: objSchema({ deleted: { type: "boolean" }, id: { type: "string" } }, ["deleted"]),
  },
  {
    name: "maintenance_decay",
    description: "Apply relevance decay to stored facts.",
    access: "write",
    inputSchema: objSchema({
      half_life_days: { type: "number", exclusiveMinimum: 0 },
      namespace: NS_PROP,
    }),
    outputSchema: objSchema({ updated: { type: "integer" } }, ["updated"]),
  },
  {
    name: "maintenance_prune",
    description: "Prune stale, low-relevance, or orphaned nodes (supports dry_run).",
    access: "write",
    inputSchema: objSchema({
      older_than: { type: "string" },
      min_relevance: { type: "number" },
      orphaned: { type: "boolean" },
      max_delete: { type: "integer", minimum: 1 },
      dry_run: { type: "boolean" },
      namespace: NS_PROP,
    }),
    outputSchema: objSchema({ deleted: { type: "integer" }, dry_run: { type: "boolean" } }, [
      "deleted",
      "dry_run",
    ]),
  },
  {
    name: "maintenance_dedupe",
    description: "Find and optionally merge duplicate entities.",
    access: "write",
    inputSchema: objSchema({ dry_run: { type: "boolean" }, namespace: NS_PROP }),
    outputSchema: objSchema({ merged: { type: "integer" }, candidates: { type: "integer" } }, [
      "merged",
      "candidates",
    ]),
  },
];

export const ALL_TOOLS: readonly ToolSpec[] = [...READ_TOOLS, ...WRITE_TOOLS];
export const TOOL_BY_NAME: ReadonlyMap<string, ToolSpec> = new Map(
  ALL_TOOLS.map((t) => [t.name, t]),
);

export function listTools(includeWrite = false): ToolSpec[] {
  return includeWrite ? [...ALL_TOOLS] : [...READ_TOOLS];
}
