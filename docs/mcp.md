# MCP Server

TigerMem includes a zero-dependency **JSON-RPC 2.0 MCP stdio server** (`tigermem.mcp.server` / `typescript/src/mcp.ts`). It runs in **read-only mode by default**; write tools are exposed only when explicitly opted in.

## Starting the Server

```bash
# Read-only (default)
tigermem mcp

# Enable write tools
tigermem mcp --tools write

# All tools
tigermem mcp --tools all
```

Or install the MCP configuration into a supported coding agent (`claude`, `cursor`, `codex`, `vscode`, `gemini`, `windsurf`):

```bash
tigermem install claude --dry-run
tigermem install cursor --tools write
```

## Protocol & Safety Features

- **Protocol version:** `2024-11-05` (server name `tigermem`).
- **Read-only Cypher guard:** `run_cypher` parses and rejects mutating clauses (`CREATE`, `MERGE`, `DELETE`, `DETACH`, `SET`, `REMOVE`, `DROP`, `ALTER`, `TRUNCATE`, `LOAD CSV`, `FOREACH`) outside string literals and comments, returning `read_only_query`.
- **Structured errors with deduplicated hints:** Tool failures return a structured `ToolError` payload (`error`, `error_type`, `code`, `field`, `hint`, `retryable`, `tool`). `SessionHintTracker` emits each error code's remediation hint once per session to save context tokens.
- **Secret redaction:** Credentials (`TIGERMEM_TG_TOKEN`, `TIGERMEM_TG_SECRET`) are stripped from error responses automatically.

## Exposed Tools

### Read Tools (default)

| Tool | Purpose |
|---|---|
| `retrieve` | Retrieve source passages and graph facts for a natural-language query. |
| `search` | Search entities and passages. |
| `neighbors` | Traverse neighbors around an entity. |
| `graph_diff` | Show graph changes in a time window. |
| `check_answerable` | Check whether the graph has evidence to answer a query. |
| `check_citations` | Verify evidence quotes against stored sources. |
| `get_entity` / `list_entities` / `find_entities` | Read, list, or search entities. |
| `get_relation` / `list_relations` | Read or list relations. |
| `get_preference` / `list_preferences` | Read or list preferences. |
| `get_decision` / `list_decisions` | Read or list decision traces. |
| `list_sources` | List ingested sources. |
| `run_cypher` | Execute a guarded read-only Cypher query. |

### Write Tools (`--tools write` or `--tools all`)

| Tool | Purpose |
|---|---|
| `insert_text` / `insert_facts` | Ingest unstructured text or structured facts. |
| `create_entity` / `delete_entity` | Create or delete an entity. |
| `merge_entities` / `unmerge_entities` | Merge duplicate entities or revert a merge. |
| `create_relation` / `end_relation` / `delete_relation` | Create, end, or delete a relation. |
| `maintenance_decay` / `maintenance_prune` / `maintenance_dedupe` | Run relevance decay, pruning, or deduplication. |
