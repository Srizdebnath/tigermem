# Error Codes & Remediation

Every `TigerMemError` carries a stable `code`, optional `field`, `retryable` flag, and a remediation `hint` (accessible via `err.to_dict()` in Python, `err.toJSON()` in TypeScript, and `ToolError` in MCP).

## Exception Hierarchy

| Class | Default Retryable | Typical Cause |
|---|---|---|
| `ValidationError` | No | Invalid arguments, schema violations, read-only query violations. |
| `NotFoundError` | No | Missing entity, relation, preference, decision, or source ID. |
| `ConflictError` | No | Immutable identity change, certified relation, merge order conflict. |
| `ExtractionError` | Depends | LLM extraction, auth, rate limit, or output schema failure. |
| `SetupError` | No | Missing optional package or outdated dependency. |
| `PromptTemplateError` | No | Invalid `{text}` / `{instructions}` template placeholders. |
| `StoreError` | No | Auth failure, wrong engine, database not found, read-only store. |
| `TransientError` | Yes | Unreachable host, paused workgroup, busy server, lost connection. |
| `InternalError` | No | Unexpected unmapped error at CLI/MCP boundary. |

## Error Code Reference

### Validation, Schema & Input

- `invalid_argument` / `invalid_input` / `validation_error` — Argument, option, or input field has an invalid value, type, or range.
- `value_below_min` / `value_above_max` — Numeric value violates a declared schema minimum or maximum.
- `unknown_key` — Unrecognized key or option passed to a call.
- `credential_in_project` — Raw credential detected in a project config file.
- `invalid_setting` — Missing or invalid `TIGERMEM_*` setting or flag.
- `llm_required` — Requested tier requires a configured LLM.
- `embedder_required` — `embeddings` seeds or rerank tier requires an embedder.
- `schema_required` — Strict schema mode or export requires an active schema.
- `schema_violation` — Write breaks the strict TBox schema.
- `unknown_entity_type` / `unknown_relation_type` / `unknown_property` — Type or property is not declared in the active TBox schema.
- `unsupported_language` / `unsupported_citation` — Requested code language or citation is not supported.
- `schema_outdated` — Attempted to overwrite a newer stored schema with an older version.
- `immutable_identity` — Attempted to mutate an ID-bearing field (use `entities.retype` for type changes).
- `external_id_conflict` — Conflicting external IDs for the same entity.
- `unknown_reference` — Referenced entity or relation ID does not exist in the namespace.
- `invalid_cursor` — Malformed or mismatched pagination cursor.
- `invalid_resolver_decision` — Custom entity resolver returned an invalid decision.
- `unbound_variable` — Query plan references an undeclared variable.
- `unsupported_plan` — Query plan shape is not supported.
- `invalid_prompt_template` — Malformed extraction prompt template.

### State & Lifecycle

- `not_found` — Requested object ID was not found in the active namespace.
- `entity_not_found` / `relation_not_found` / `preference_not_found` / `decision_not_found` — Typed not-found code carrying the missing object kind.
- `already_exists` — Object ID or renamed property key already exists.
- `relation_certified` — Operation blocked by a human-certified relation.
- `relation_invalidated` — Relation was superseded or retired.
- `preference_invalidated` — Preference was superseded by its opposite stance.
- `merge_reverted` — Merge was already reverted.
- `merge_order` — A later merge must be reverted before this one.
- `unfinished_move` — Previous merge or retype stopped partway; re-run it to finish.
- `graph_closed` — Closed `TigerMem` client cannot be reused.
- `store_closed` — Closed `GraphStore` cannot be reused.

### Security, Limits & MCP

- `read_only_query` — `run_cypher` rejected a mutating Cypher clause.
- `remote_code_disabled` — Remote git URL indexing is disabled on this MCP server.
- `profile_required` — MCP tool profile does not permit the requested argument.
- `tool_not_served` — MCP tool intentionally omitted by server mode.
- `cypher_query_limit` — Cypher statement exceeds length or nesting limit.
- `cypher_run_limit` — Raw Cypher query hit `timeout` or `max_rows`.
- `scan_too_large` — Duplicate scan exceeded `max_comparisons`.
- `delete_limit` — Prune exceeded `max_delete`.
- `write_disabled` — Writes are disabled for this store or session.
- `unsupported_operation` — Operation is not supported by the configured store or mode.
- `missing_package` / `outdated_package` — Optional dependency missing or too old.

### Extraction & LLM

- `extraction_failed` — LLM extraction failed.
- `llm_rate_limited` *(retryable)* — Provider rate-limited or overloaded.
- `llm_auth_failed` — Missing or rejected LLM API key.
- `llm_model_not_found` — Unknown model name for provider.
- `llm_unavailable` — Configured LLM provider or model is unavailable.
- `invalid_llm_output` — Output failed schema validation or hit `max_tokens`.

### Storage & TigerGraph Savanna

- `query_failed` — Backend rejected a query.
- `inexact_value` — Driver cannot represent a numeric value exactly.
- `invalid_stored_data` — Malformed stored `TMNode` or `TMEdge` document.
- `store_unreachable` — Network/connection failure reaching backend.
- `store_locked` — Another process holds the local SQLite database lock.
- `store_migration_required` — Stored schema version does not match SDK expectations.
- `store_not_started` — Savanna Cloud workgroup is paused or still starting up.
- `store_auth_failed` — Missing or rejected `TIGERMEM_TG_TOKEN` / `TIGERMEM_TG_SECRET`.
- `plan_limit` — Account hit a TigerGraph plan or quota limit.
- `unsupported_store_version` — TigerGraph server version is too old.
- `database_not_found` — `TIGERMEM_TG_GRAPH` (or SQLite file in read-only mode) does not exist.
- `wrong_engine` — Server does not match the configured backend.
- `read_only_store` — Write attempted on a read-only store.
- `unsupported_read` — Store does not support this read operation.
- `inconsistent_snapshot` — Export could not read a single consistent snapshot.
- `graph_unavailable` — Graph is unregistered, paused, or inaccessible to the token.
- `write_too_large` — Payload exceeds backend write limit.
- `write_conflict` — Concurrent write conflict after retries exhausted.
- `store_error` / `transient_error` — Generic backend error / transient backend failure safe to retry.
- `tigervector_not_configured` — `tigervector` seed tier used without TigerVector configured on the graph.
- `store_busy` — Server timed out or was too busy.
- `connection_lost` — Connection dropped mid-call; safe to retry idempotent writes.
- `internal_error` — Unexpected unmapped error.

For exact machine-readable definitions and warning codes, see `src/tigermem/errors.py` and `typescript/src/errors.ts`.
