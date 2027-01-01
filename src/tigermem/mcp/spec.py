"""Complete MCP tool metadata, option docs, JSON schemas, and ToolError model."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any, Literal

ToolAccess = Literal["read", "write"]

ERROR_HINTS: dict[str, str] = {
    "validation_error": "Check argument names, types, and required fields against tools/list inputSchema.",
    "not_found": "Verify the record ID and namespace exist using list_* or find_entities.",
    "conflict": "A conflicting record or revision already exists; inspect versions before retrying.",
    "read_only_query": "run_cypher only allows read-only queries (MATCH/RETURN/WITH/WHERE). Remove mutating clauses.",
    "write_disabled": "Write tools are disabled on this MCP server. Restart with '--tools write' to enable mutations.",
    "store_closed": "The backing store connection is closed. Reinitialize the server or create a new client.",
    "store_auth_failed": "Verify TIGERMEM_TG_TOKEN or TIGERMEM_TG_SECRET credentials for Savanna Cloud.",
    "store_not_started": "TigerGraph Savanna workgroup appears paused or starting up. Resume it and retry.",
    "database_not_found": "Verify TIGERMEM_TG_GRAPH matches an existing graph on the target TigerGraph host.",
    "transient_error": "Temporary backend error. Retry with exponential backoff.",
    "tool_not_found": "Use tools/list to inspect the available tools for this server mode.",
    "internal_error": "Inspect server stderr logs for details; credentials are redacted automatically.",
}


@dataclass(frozen=True)
class ToolError:
    """Structured MCP tool error payload matching the TigerMem contract."""

    error: str
    error_type: str
    code: str
    tool: str
    hint: str | None = None
    field: str | None = None
    retryable: bool = False

    def to_dict(self) -> dict[str, Any]:
        payload: dict[str, Any] = {
            "error": self.error,
            "error_type": self.error_type,
            "code": self.code,
            "field": self.field,
            "hint": self.hint,
            "retryable": self.retryable,
            "tool": self.tool,
        }
        return payload


@dataclass(frozen=True)
class ToolSpec:
    """Static definition of a single MCP tool."""

    name: str
    description: str
    access: ToolAccess
    input_schema: dict[str, Any]
    output_schema: dict[str, Any]

    def to_mcp_dict(self) -> dict[str, Any]:
        return {
            "name": self.name,
            "description": self.description,
            "inputSchema": self.input_schema,
            "outputSchema": self.output_schema,
            "annotations": {
                "readOnlyHint": self.access == "read",
                "destructiveHint": self.access == "write",
            },
        }


def _obj_schema(
    properties: dict[str, Any],
    required: list[str] | None = None,
) -> dict[str, Any]:
    schema: dict[str, Any] = {
        "type": "object",
        "properties": properties,
        "additionalProperties": False,
    }
    if required:
        schema["required"] = required
    return schema


def _list_output(item_desc: str = "Result record.") -> dict[str, Any]:
    return _obj_schema(
        {
            "items": {"type": "array", "items": {"type": "object", "description": item_desc}},
            "count": {"type": "integer"},
            "next_cursor": {"type": ["string", "null"]},
        },
        required=["items", "count"],
    )


def _record_output(description: str = "Record object.") -> dict[str, Any]:
    return _obj_schema(
        {
            "record": {"type": ["object", "null"], "description": description},
        },
        required=["record"],
    )


_NS_PROP = {"type": "string", "description": "Optional namespace override."}
_LIMIT_PROP = {"type": "integer", "minimum": 1, "maximum": 1000, "description": "Maximum number of items to return."}
_CURSOR_PROP = {"type": "string", "description": "Pagination cursor from a previous call."}
_ID_PROP = {"type": "string", "description": "Canonical record ID."}

READ_TOOLS: tuple[ToolSpec, ...] = (
    ToolSpec(
        name="retrieve",
        description="Retrieve relevant source passages and graph facts for a natural-language query.",
        access="read",
        input_schema=_obj_schema(
            {
                "query": {"type": "string", "description": "Question or topic to retrieve context for."},
                "namespace": _NS_PROP,
                "depth": {"type": "integer", "minimum": 0, "maximum": 6, "description": "Graph traversal depth."},
                "max_nodes": {"type": "integer", "minimum": 1, "maximum": 500, "description": "Max nodes visited."},
                "budget_tokens": {"type": "integer", "minimum": 64, "description": "Token budget for packed context."},
                "as_of": {"type": "string", "description": "ISO timestamp for valid-time snapshot."},
                "known_at": {"type": "string", "description": "ISO timestamp for system-time snapshot."},
                "types": {"type": "array", "items": {"type": "string"}, "description": "Entity type filter."},
                "relation_types": {
                    "type": "array",
                    "items": {"type": "string"},
                    "description": "Relation type filter.",
                },
                "include_invalidated": {"type": "boolean", "description": "Include retired/superseded facts."},
                "explain": {"type": "boolean", "description": "Include score breakdown."},
            },
            required=["query"],
        ),
        output_schema=_obj_schema(
            {
                "context": {"type": "string"},
                "passages": {"type": "array", "items": {"type": "object"}},
                "facts": {"type": "array", "items": {"type": "object"}},
                "tiers": {"type": "object"},
            },
            required=["context"],
        ),
    ),
    ToolSpec(
        name="search",
        description="Search entities and/or source passages by ranked lexical similarity.",
        access="read",
        input_schema=_obj_schema(
            {
                "query": {"type": "string", "description": "Search query text."},
                "namespace": _NS_PROP,
                "limit": _LIMIT_PROP,
                "types": {"type": "array", "items": {"type": "string"}, "description": "Optional entity types."},
            },
            required=["query"],
        ),
        output_schema=_list_output("Ranked search hit."),
    ),
    ToolSpec(
        name="neighbors",
        description="List adjacent entities and connecting relations for an entity ID.",
        access="read",
        input_schema=_obj_schema(
            {
                "entity_id": _ID_PROP,
                "namespace": _NS_PROP,
                "direction": {"type": "string", "enum": ["in", "out", "both"], "description": "Edge direction."},
                "limit": _LIMIT_PROP,
                "relation_types": {"type": "array", "items": {"type": "string"}},
            },
            required=["entity_id"],
        ),
        output_schema=_list_output("Neighbor entry."),
    ),
    ToolSpec(
        name="graph_diff",
        description="Summarize facts added, updated, or retired within a time window.",
        access="read",
        input_schema=_obj_schema(
            {
                "since": {"type": "string", "description": "Start ISO timestamp (inclusive)."},
                "until": {"type": "string", "description": "End ISO timestamp (inclusive)."},
                "entity": {"type": "string", "description": "Optional entity ID filter."},
                "timeline": {"type": "boolean", "description": "Return chronological timeline entries."},
                "limit": _LIMIT_PROP,
                "namespace": _NS_PROP,
            }
        ),
        output_schema=_obj_schema(
            {
                "added": {"type": "array", "items": {"type": "object"}},
                "updated": {"type": "array", "items": {"type": "object"}},
                "retired": {"type": "array", "items": {"type": "object"}},
            },
            required=["added", "updated", "retired"],
        ),
    ),
    ToolSpec(
        name="check_answerable",
        description="Check whether the graph has ontology term coverage and connectivity to answer a question.",
        access="read",
        input_schema=_obj_schema(
            {
                "question": {"type": "string", "description": "Question to assess."},
                "terms": {"type": "array", "items": {"type": "string"}, "description": "Explicit terms to check."},
                "depth": {"type": "integer", "minimum": 0, "maximum": 6},
                "namespace": _NS_PROP,
            },
            required=["question"],
        ),
        output_schema=_obj_schema(
            {
                "answerable": {"type": "boolean"},
                "matched_terms": {"type": "array", "items": {"type": "string"}},
                "missing_terms": {"type": "array", "items": {"type": "string"}},
                "reason": {"type": "string"},
            },
            required=["answerable"],
        ),
    ),
    ToolSpec(
        name="check_citations",
        description="Verify [n] citation markers in an answer against retrieved evidence records.",
        access="read",
        input_schema=_obj_schema(
            {
                "answer": {"type": "string", "description": "Generated answer text containing [n] markers."},
                "evidence": {"type": "array", "items": {"type": "object"}, "description": "Evidence records."},
                "namespace": _NS_PROP,
            },
            required=["answer"],
        ),
        output_schema=_obj_schema(
            {
                "valid": {"type": "boolean"},
                "cited": {"type": "array", "items": {"type": "integer"}},
                "invalid": {"type": "array", "items": {"type": "integer"}},
                "uncited": {"type": "array", "items": {"type": "integer"}},
            },
            required=["valid"],
        ),
    ),
    ToolSpec(
        name="get_entity",
        description="Fetch a single entity by canonical ID.",
        access="read",
        input_schema=_obj_schema({"id": _ID_PROP, "namespace": _NS_PROP}, required=["id"]),
        output_schema=_record_output("Entity record."),
    ),
    ToolSpec(
        name="list_entities",
        description="List entities with optional type filter and pagination.",
        access="read",
        input_schema=_obj_schema(
            {"type": {"type": "string"}, "limit": _LIMIT_PROP, "cursor": _CURSOR_PROP, "namespace": _NS_PROP}
        ),
        output_schema=_list_output("Entity record."),
    ),
    ToolSpec(
        name="find_entities",
        description="Find entities matching a name or alias (exact and optional fuzzy matching).",
        access="read",
        input_schema=_obj_schema(
            {
                "query": {"type": "string", "description": "Name or alias to match."},
                "type": {"type": "string"},
                "limit": _LIMIT_PROP,
                "namespace": _NS_PROP,
            },
            required=["query"],
        ),
        output_schema=_list_output("Matching entity."),
    ),
    ToolSpec(
        name="get_relation",
        description="Fetch the current revision of a relation by ID.",
        access="read",
        input_schema=_obj_schema({"id": _ID_PROP, "namespace": _NS_PROP}, required=["id"]),
        output_schema=_record_output("Relation record."),
    ),
    ToolSpec(
        name="list_relations",
        description="List relations with optional endpoint and type filters.",
        access="read",
        input_schema=_obj_schema(
            {
                "type": {"type": "string"},
                "from_entity": {"type": "string"},
                "to_entity": {"type": "string"},
                "limit": _LIMIT_PROP,
                "cursor": _CURSOR_PROP,
                "namespace": _NS_PROP,
            }
        ),
        output_schema=_list_output("Relation record."),
    ),
    ToolSpec(
        name="get_preference",
        description="Fetch a preference record by ID.",
        access="read",
        input_schema=_obj_schema({"id": _ID_PROP, "namespace": _NS_PROP}, required=["id"]),
        output_schema=_record_output("Preference record."),
    ),
    ToolSpec(
        name="list_preferences",
        description="List preferences with optional subject filter.",
        access="read",
        input_schema=_obj_schema(
            {"subject_entity": {"type": "string"}, "limit": _LIMIT_PROP, "cursor": _CURSOR_PROP, "namespace": _NS_PROP}
        ),
        output_schema=_list_output("Preference record."),
    ),
    ToolSpec(
        name="get_decision",
        description="Fetch a decision trace record by ID.",
        access="read",
        input_schema=_obj_schema({"id": _ID_PROP, "namespace": _NS_PROP}, required=["id"]),
        output_schema=_record_output("DecisionTrace record."),
    ),
    ToolSpec(
        name="list_decisions",
        description="List decision traces with optional actor/status filters.",
        access="read",
        input_schema=_obj_schema(
            {
                "actor_entity": {"type": "string"},
                "status": {"type": "string"},
                "limit": _LIMIT_PROP,
                "cursor": _CURSOR_PROP,
                "namespace": _NS_PROP,
            }
        ),
        output_schema=_list_output("DecisionTrace record."),
    ),
    ToolSpec(
        name="list_sources",
        description="List ingested sources and their latest version metadata.",
        access="read",
        input_schema=_obj_schema({"limit": _LIMIT_PROP, "cursor": _CURSOR_PROP, "namespace": _NS_PROP}),
        output_schema=_list_output("SourceInfo record."),
    ),
    ToolSpec(
        name="run_cypher",
        description="Execute a read-only openCypher query guarded against mutations.",
        access="read",
        input_schema=_obj_schema(
            {
                "query": {"type": "string", "description": "Read-only openCypher query."},
                "params": {"type": "object", "description": "Optional query parameters."},
                "max_rows": {"type": "integer", "minimum": 1, "maximum": 10000},
                "timeout": {"type": "number", "exclusiveMinimum": 0},
                "namespace": _NS_PROP,
            },
            required=["query"],
        ),
        output_schema=_obj_schema(
            {
                "rows": {"type": "array", "items": {"type": "object"}},
                "count": {"type": "integer"},
                "truncated": {"type": "boolean"},
            },
            required=["rows", "count"],
        ),
    ),
)

WRITE_TOOLS: tuple[ToolSpec, ...] = (
    ToolSpec(
        name="insert_text",
        description="Ingest unstructured text, extracting entities, relations, preferences, and decisions.",
        access="write",
        input_schema=_obj_schema(
            {
                "text": {"type": "string", "description": "Source text to ingest."},
                "source_id": {"type": "string", "description": "Stable source identifier."},
                "event_time": {"type": "string", "description": "ISO timestamp for when facts held."},
                "chunking": {"type": "string", "enum": ["tokens", "markdown"]},
                "force": {"type": "boolean"},
                "replace_source": {"type": "boolean"},
                "namespace": _NS_PROP,
            },
            required=["text", "source_id"],
        ),
        output_schema=_obj_schema(
            {
                "source_version_id": {"type": ["string", "null"]},
                "warnings": {"type": "array", "items": {"type": "object"}},
                "tiers": {"type": "object"},
                "source_diff": {"type": ["object", "null"]},
            }
        ),
    ),
    ToolSpec(
        name="insert_facts",
        description="Insert structured entities, relations, preferences, decisions, and evidence directly.",
        access="write",
        input_schema=_obj_schema(
            {
                "entities": {"type": "array", "items": {"type": "object"}},
                "relations": {"type": "array", "items": {"type": "object"}},
                "preferences": {"type": "array", "items": {"type": "object"}},
                "decisions": {"type": "array", "items": {"type": "object"}},
                "evidence": {"type": "array", "items": {"type": "object"}},
                "placeholders": {"type": "boolean"},
                "namespace": _NS_PROP,
            }
        ),
        output_schema=_obj_schema(
            {
                "entities_written": {"type": "integer"},
                "relations_written": {"type": "integer"},
                "warnings": {"type": "array", "items": {"type": "object"}},
            }
        ),
    ),
    ToolSpec(
        name="create_entity",
        description="Create or upsert an entity record.",
        access="write",
        input_schema=_obj_schema(
            {
                "type": {"type": "string"},
                "name": {"type": "string"},
                "aliases": {"type": "array", "items": {"type": "string"}},
                "properties": {"type": "object"},
                "namespace": _NS_PROP,
            },
            required=["type", "name"],
        ),
        output_schema=_record_output("Created entity."),
    ),
    ToolSpec(
        name="delete_entity",
        description="Delete an entity by ID.",
        access="write",
        input_schema=_obj_schema({"id": _ID_PROP, "namespace": _NS_PROP}, required=["id"]),
        output_schema=_obj_schema({"deleted": {"type": "boolean"}, "id": {"type": "string"}}, required=["deleted"]),
    ),
    ToolSpec(
        name="merge_entities",
        description="Merge an absorbed entity into a survivor entity, rewriting incident edges.",
        access="write",
        input_schema=_obj_schema(
            {
                "survivor_id": {"type": "string"},
                "absorbed_id": {"type": "string"},
                "actor": {"type": "string"},
                "note": {"type": "string"},
                "namespace": _NS_PROP,
            },
            required=["survivor_id", "absorbed_id"],
        ),
        output_schema=_record_output("MergeRecord."),
    ),
    ToolSpec(
        name="unmerge_entities",
        description="Revert a previous entity merge using its merge ID.",
        access="write",
        input_schema=_obj_schema({"merge_id": {"type": "string"}, "namespace": _NS_PROP}, required=["merge_id"]),
        output_schema=_obj_schema({"unmerged": {"type": "boolean"}}, required=["unmerged"]),
    ),
    ToolSpec(
        name="create_relation",
        description="Create a versioned relation between two entities.",
        access="write",
        input_schema=_obj_schema(
            {
                "from_entity": {"type": "string"},
                "type": {"type": "string"},
                "to_entity": {"type": "string"},
                "properties": {"type": "object"},
                "event_time": {"type": "string"},
                "namespace": _NS_PROP,
            },
            required=["from_entity", "type", "to_entity"],
        ),
        output_schema=_record_output("Created relation."),
    ),
    ToolSpec(
        name="end_relation",
        description="Retire the current revision of a relation as of a given timestamp.",
        access="write",
        input_schema=_obj_schema(
            {"id": _ID_PROP, "at": {"type": "string"}, "namespace": _NS_PROP},
            required=["id"],
        ),
        output_schema=_record_output("Retired relation."),
    ),
    ToolSpec(
        name="delete_relation",
        description="Delete a relation by ID.",
        access="write",
        input_schema=_obj_schema({"id": _ID_PROP, "namespace": _NS_PROP}, required=["id"]),
        output_schema=_obj_schema({"deleted": {"type": "boolean"}, "id": {"type": "string"}}, required=["deleted"]),
    ),
    ToolSpec(
        name="maintenance_decay",
        description="Apply relevance decay to stored facts.",
        access="write",
        input_schema=_obj_schema({"half_life_days": {"type": "number", "exclusiveMinimum": 0}, "namespace": _NS_PROP}),
        output_schema=_obj_schema({"updated": {"type": "integer"}}, required=["updated"]),
    ),
    ToolSpec(
        name="maintenance_prune",
        description="Prune stale, low-relevance, or orphaned nodes (supports dry_run).",
        access="write",
        input_schema=_obj_schema(
            {
                "older_than": {"type": "string"},
                "min_relevance": {"type": "number"},
                "orphaned": {"type": "boolean"},
                "max_delete": {"type": "integer", "minimum": 1},
                "dry_run": {"type": "boolean"},
                "namespace": _NS_PROP,
            }
        ),
        output_schema=_obj_schema(
            {"deleted": {"type": "integer"}, "dry_run": {"type": "boolean"}},
            required=["deleted", "dry_run"],
        ),
    ),
    ToolSpec(
        name="maintenance_dedupe",
        description="Find and optionally merge duplicate entities.",
        access="write",
        input_schema=_obj_schema({"dry_run": {"type": "boolean"}, "namespace": _NS_PROP}),
        output_schema=_obj_schema(
            {"merged": {"type": "integer"}, "candidates": {"type": "integer"}},
            required=["merged", "candidates"],
        ),
    ),
)

ALL_TOOLS: tuple[ToolSpec, ...] = READ_TOOLS + WRITE_TOOLS
TOOL_BY_NAME: dict[str, ToolSpec] = {spec.name: spec for spec in ALL_TOOLS}


def list_tools(*, include_write: bool = False) -> list[ToolSpec]:
    """Return tools exposed for the selected server mode."""
    return list(ALL_TOOLS if include_write else READ_TOOLS)


__all__ = [
    "ALL_TOOLS",
    "ERROR_HINTS",
    "READ_TOOLS",
    "TOOL_BY_NAME",
    "WRITE_TOOLS",
    "ToolAccess",
    "ToolError",
    "ToolSpec",
    "list_tools",
]
