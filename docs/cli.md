# CLI Reference

The `tigermem` CLI wraps runtime setup, CRUD resources, retrieval, diffing, maintenance, and the stdio MCP server. All commands emit JSON by default.

## Global Flags

| Flag | Env Var | Description |
|---|---|---|
| `--store {sqlite,tigergraph}` | `TIGERMEM_STORE` | Graph store backend. |
| `--namespace, -n` | `TIGERMEM_NAMESPACE` | Isolated graph namespace. |
| `--level {light,balanced,max}` | `TIGERMEM_LEVEL` | Capability preset. |
| `--max-tier {light,balanced,max}` | `TIGERMEM_MAX_TIER` | Cost/tier ceiling. |
| `--schema-mode {off,warn,strict}` | `TIGERMEM_SCHEMA_MODE` | TBox validation mode. |
| `--tg-host` | `TIGERMEM_TG_HOST` | TigerGraph Savanna HTTPS host. |
| `--tg-graph` | `TIGERMEM_TG_GRAPH` | TigerGraph graph name. |
| `--tg-token` | `TIGERMEM_TG_TOKEN` | TigerGraph bearer token. |
| `--tg-secret` | `TIGERMEM_TG_SECRET` | TigerGraph secret for token exchange. |
| `--tg-port` | `TIGERMEM_TG_PORT` | TigerGraph port (default `443`). |
| `--sqlite-path` | `TIGERMEM_SQLITE_PATH` | SQLite file path (default `:memory:`). |

## Commands

| Command | Subcommands / Flags |
|---|---|
| `doctor` | Verify config, store factory, and connectivity. |
| `init` | Write a `.env` template (`--path`, `--force`, `--dry-run`). |
| `install <agent>` | Write MCP config for `claude`, `cursor`, `codex`, `vscode`, `gemini`, or `windsurf` (`--tools`, `--config-path`, `--dry-run`). |
| `insert` | `text` (`--source-id`, `--text`/`--file`, `--event-time`, `--chunking`, `--force`, `--replace-source`) or `facts` (`--json`). |
| `retrieve <query>` | `--depth`, `--max-nodes`, `--budget-tokens`, `--as-of`, `--known-at`, `--explain`. |
| `search <query>` | `--limit`. |
| `diff` | `--since`, `--until`, `--entity`, `--timeline`, `--limit`. |
| `entity` | `get`, `list`, `find`, `create`, `update`, `retype`, `delete`, `evidence`, `merges`, `merge`, `unmerge`. |
| `relation` | `get`, `list`, `versions`, `evidence`, `create`, `update`, `correct`, `end`, `certify`, `delete`. |
| `preference` | `get`, `list`, `versions`, `create`, `update`, `delete`. |
| `decision` | `get`, `list`, `create`, `update`, `delete`. |
| `source` | `list`, `versions`, `forget` (`--mode {retire,erase}`, `--dry-run`). |
| `maintenance` | `decay`, `prune`, `duplicate-entities`, `dedupe`, `rename-type`, `migrate-attributes`, `doctor`. |
| `export-typed-schema` | Export a TBox schema as typed TigerGraph GSQL DDL + loading job (`--schema-file`, `--schema-json`, `--graph-name`, `--job-name`, `--vector-dim`, `--output-dir`, `--no-reverse-edges`). |
| `mcp` | Run stdio MCP server (`--tools {read,write,all}`). |
