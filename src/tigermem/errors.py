from __future__ import annotations

import errno
import json
import re
import socket
import unicodedata
from collections.abc import Mapping
from typing import TYPE_CHECKING, Any, Literal
from urllib.parse import unquote

if TYPE_CHECKING:
    from .models import SchemaViolation

__all__ = [
    "HINTS",
    "STORE_CLOSED_MESSAGE",
    "WARNING_HINTS",
    "ConflictError",
    "ErrorCode",
    "ExtractionError",
    "InternalError",
    "NotFoundError",
    "PromptTemplateError",
    "SetupError",
    "StoreError",
    "TigerMemError",
    "TransientError",
    "ValidationError",
    "WarningCode",
    "connection_lost",
    "connection_reason",
    "error_reason",
    "escape_controls",
    "graph_unavailable",
    "inconsistent_snapshot",
    "internal_error",
    "mask_uri",
    "mcp_warning_hints",
    "missing_store",
    "needs_llm",
    "read_only_store",
    "redact_secret",
    "redact_uri",
    "redact_uris",
    "redact_urls",
    "require_encoded_userinfo",
    "split_scheme",
    "stored_data_error",
    "unsupported_read",
]


ErrorCode = Literal[
    "invalid_argument",
    "invalid_input",
    "unknown_key",
    "credential_in_project",
    "invalid_setting",
    "llm_required",
    "llm_unavailable",
    "embedder_required",
    "schema_required",
    "schema_violation",
    "schema_outdated",
    "immutable_identity",
    "external_id_conflict",
    "unknown_reference",
    "relation_certified",
    "relation_invalidated",
    "preference_invalidated",
    "merge_reverted",
    "merge_order",
    "unfinished_move",
    "invalid_cursor",
    "invalid_resolver_decision",
    "unbound_variable",
    "unsupported_plan",
    "read_only_query",
    "remote_code_disabled",
    "profile_required",
    "tool_not_served",
    "cypher_query_limit",
    "cypher_run_limit",
    "scan_too_large",
    "delete_limit",
    "missing_package",
    "outdated_package",
    "not_found",
    "entity_not_found",
    "relation_not_found",
    "preference_not_found",
    "decision_not_found",
    "already_exists",
    "conflict",
    "extraction_failed",
    "llm_rate_limited",
    "llm_auth_failed",
    "llm_model_not_found",
    "invalid_llm_output",
    "invalid_prompt_template",
    "query_failed",
    "inexact_value",
    "invalid_stored_data",
    "graph_closed",
    "store_closed",
    "store_error",
    "transient_error",
    "store_unreachable",
    "store_locked",
    "store_migration_required",
    "store_not_started",
    "store_auth_failed",
    "plan_limit",
    "unsupported_store_version",
    "database_not_found",
    "wrong_engine",
    "read_only_store",
    "unsupported_read",
    "inconsistent_snapshot",
    "graph_unavailable",
    "write_too_large",
    "write_conflict",
    "write_disabled",
    "store_busy",
    "connection_lost",
    "internal_error",
    "validation_error",
    "unsupported_operation",
    "unsupported_language",
    "unsupported_citation",
    "unknown_relation_type",
    "unknown_property",
    "unknown_entity_type",
    "tigervector_not_configured",
    "value_below_min",
    "value_above_max",
]

HINTS: dict[ErrorCode, str] = {
    "invalid_argument": (
        "An argument, input field, or option has an invalid value. Use the message and `field` to locate it "
        "and supply the required type, format, or range."
    ),
    "invalid_input": (
        "An input field or option has an invalid value. Use the message and `field` to locate it and supply the "
        "required type, format, or range."
    ),
    "unknown_key": (
        "The call does not accept the key or option named in the message. Rename it to the `did you mean` "
        "suggestion when present; otherwise check the accepted keys for that call. Preserve the intended "
        "value."
    ),
    "credential_in_project": (
        "Keep raw credentials out of project files. Pass --global to write the entry, with the credential in its "
        "`env`, to your private user config. For the login or the LLM key, --auth-env NAME or --llm-api-key-env NAME "
        "writes only the name of the variable that holds it."
    ),
    "invalid_setting": (
        "A graph setting is missing or invalid. Correct the setting named by the message or `field` in the "
        "graph options, CLI flag, or corresponding `TIGERMEM_*` environment variable, then reconnect."
    ),
    "llm_required": (
        "The call needs an LLM and none is configured. Configure one: the `llm` option, or `--llm-provider` "
        "and `--llm-model` in the CLI and MCP server. Do not lower `level` or turn the feature off to avoid "
        "the LLM unless the user asks."
    ),
    "embedder_required": (
        "The `embeddings` seeds or rerank tier needs an embedder. Pass one with the SDK's `embedder` option. The CLI "
        "and MCP server cannot take one: there, ask the user before you use the tier the message names instead."
    ),
    "schema_required": (
        "Strict schema mode, exporting the schema, or suggesting what it lacks needs a schema. Pass one: the "
        "`schema` option, or `--schema` when you start the CLI or MCP server. Or store one in the namespace, which "
        "a graph or server opened later without a schema loads: the first write of a graph opened with a schema "
        "stores it. Do not switch to schema mode `warn` unless the user asks."
    ),
    "schema_violation": (
        "The write contains facts that do not match the strict schema. Correct the types, properties, "
        "endpoints, or relation counts identified in the message and retry the write. Ask the user before "
        "changing the schema or its mode."
    ),
    "schema_outdated": (
        "A newer schema version is stored in the namespace, and this graph's older schema would replace it, "
        "so the write was refused. Open the graph with the stored schema or a newer version of it, or without "
        "a schema to use the stored one. Ask the user before lowering the stored schema's version."
    ),
    "immutable_identity": (
        "The change touches a field that is part of the object's id: an entity's type, a relation's endpoints "
        "and type, or a preference's subject, stance, key, and value. Change an entity's type with `entities.retype` "
        "(CLI `entity retype`, MCP `retype_entity`). For a relation or preference, create a new one instead of "
        "updating this one."
    ),
    "external_id_conflict": (
        "Two mentions of one entity id carry different values for an external id key. External ids are an "
        "entity's stable handles, so a disagreement means they are not the same entity. Give the mentions "
        "separate ids or names, or correct the external id that is wrong. Do not drop the external id to make "
        "the write pass."
    ),
    "unknown_reference": (
        "An entity or relation id in the input does not exist in the active namespace. Correct the referenced "
        "id or namespace, or create the referenced object first when supported by the facts."
    ),
    "relation_certified": (
        "A certified relation blocks the change. Certification is a person's sign-off, so ask the user before "
        "uncertifying it. Do not uncertify it yourself to make the call pass."
    ),
    "relation_invalidated": (
        "The relation was invalidated (superseded or retired). Act on its current version. Create it again "
        "only when the facts say it holds again."
    ),
    "preference_invalidated": (
        "The preference was superseded by its opposite stance. Act on the current preference. Create it again only "
        "when the facts say it holds again."
    ),
    "merge_reverted": "The merge was already reverted. There is nothing left to undo.",
    "merge_order": (
        "A later merge moved what this merge wrote. Unmerge the later merge named in the message first, then this one."
    ),
    "unfinished_move": (
        "An earlier merge or retype of this entity stopped part way, so its facts are split between two ids. Run the "
        "call named in the message again to finish it, then run this one."
    ),
    "invalid_cursor": (
        "The cursor is malformed or does not match this listing. Restart the listing without a cursor, then "
        "pass its returned `next_cursor` unchanged with the same filters."
    ),
    "invalid_resolver_decision": (
        "A custom entity resolver returned a bad decision. Return a `ResolutionDecision` whose target is one "
        "of the offered entities, with a confidence and a reason."
    ),
    "unbound_variable": (
        "The query plan uses a variable that its `nodes` and `relations` do not declare. Declare it there, or use one "
        "of the variables the message lists."
    ),
    "unsupported_plan": (
        "A query plan reads one node, or one relation between two different nodes, and only the fields the message "
        "lists. Reshape the plan, or use `neighbors`, `find_path`, or `retrieve` for a longer path."
    ),
    "read_only_query": (
        "`run_cypher` and `query --read-only` run a single read. Write through the typed tools or commands instead. "
        "Do not reword the query to get a write past the guard."
    ),
    "remote_code_disabled": (
        "This MCP server does not fetch remote git URLs. Index a directory inside the server's working directory "
        "instead, or ask the user to restart the server with `--allow-remote-code` or `TIGERMEM_ALLOW_REMOTE_CODE=1`."
    ),
    "profile_required": (
        "This MCP server's tool profile does not allow the argument named by `field`. Leave the argument out, or ask "
        "the user to restart the server with the `--tools` profile the message names or `TIGERMEM_TOOLS`."
    ),
    "tool_not_served": (
        "This MCP server leaves the tool out on purpose: it is read-only, or it keeps every session in one "
        "namespace. Do not retry the call under another name; use the tools it lists, or ask the user to restart "
        "the server with the flag the message names."
    ),
    "cypher_query_limit": "Shorten the Cypher statement or reduce its delimiter nesting before trying again.",
    "cypher_run_limit": (
        "The raw Cypher query ran past its `timeout` or returned more rows than its `max_rows` cap or the server's "
        "own result cap, so it was stopped. Narrow it with a WHERE filter, a LIMIT, or an aggregate, then run it "
        "again. Ask the user before you raise `timeout` or `max_rows`."
    ),
    "scan_too_large": (
        "The duplicate scan would compare more same-type name and alias pairs than `max_comparisons` allows, so it did "
        "not start. Pass `type` to scan one type and the types it may merge with. Ask the user before you raise "
        "`max_comparisons`: the scan time grows with the square of the largest type's size."
    ),
    "delete_limit": (
        "The prune would remove more entities and relations than `max_delete` allows, so it removed nothing. "
        "Review its dry run and narrow the criteria, such as an earlier `older_than` or `types`. Ask the user "
        "before you raise `max_delete`."
    ),
    "missing_package": (
        "An optional package is not installed. Run the install command in the message, or ask the user to."
    ),
    "outdated_package": (
        "An optional package is older than TigerMem needs. Run the upgrade command in the message, or ask the user to."
    ),
    "not_found": (
        "The requested object id was not found in the active namespace. Check the id and namespace in the "
        "message; use the `did you mean` id when present, or list objects in that namespace to find the "
        "correct id. Do not create a placeholder to bypass the error."
    ),
    "already_exists": (
        "An object with this id already exists, or a property rename's new key is already set on an entity. Update "
        "the object, or insert it, which upserts; for a property, pick a key no entity of the type has, or drop that "
        "key first. When a retype or rename lands on a taken id, merge the two entities, or pick another type or name."
    ),
    "extraction_failed": (
        "LLM extraction failed. The message carries the first failure. Check the LLM settings and the "
        "provider, then run the insert again."
    ),
    "llm_rate_limited": (
        "The LLM provider rate limited the calls or was overloaded, so every call failed. Wait a minute and run the "
        "same call again. If it keeps happening, lower the LLM `concurrency` or set `requests_per_minute`."
    ),
    "llm_auth_failed": (
        "The LLM provider got no API key, or rejected it. Pass `api_key` in the LLM config, or set "
        "`TIGERMEM_LLM_API_KEY` or the provider's own variable. Do not write the key into source code."
    ),
    "llm_model_not_found": "The provider does not know the model. Check the model name and the provider.",
    "invalid_llm_output": (
        "The model, or a custom LLM client, returned output that does not match the pass's schema, or a reply "
        "cut off at `max_tokens`. Raise `max_tokens`, use another model, or fix the client."
    ),
    "invalid_prompt_template": (
        "A prompt template is malformed. Keep `{text}` in the user template and use no placeholder other than "
        "`{text}` and `{instructions}`."
    ),
    "query_failed": (
        "The backend rejected a query. The message keeps the engine's reason. Check any Cypher you passed yourself."
    ),
    "inexact_value": (
        "The backend driver cannot return a result value exactly. Cast the column in the query to a string "
        "for integers beyond 2^53 or wide decimals. Do not drop the column to make the call pass."
    ),
    "invalid_stored_data": (
        "A stored node or edge is malformed. Repair the document identified by the message in its namespace "
        "before reading it again."
    ),
    "graph_closed": (
        "This graph instance has been closed and cannot be reused. Create a new store and graph instance "
        "before making another call."
    ),
    "store_closed": (
        "This store instance has been closed because the last TigerMem using it closed or close() was called "
        "on the store. Open a new store for the next graph; do not reuse the closed store."
    ),
    "store_unreachable": (
        "The connection to the backend failed. Check the host, port, and reason in the message, verify the "
        "TigerGraph Savanna Cloud workgroup is running and reachable from this process, and correct the address "
        "or network access before retrying."
    ),
    "store_locked": (
        "Another process has the local database file open. Stop that process or use a different database path, "
        "then open the store again. Do not delete database files to release the lock."
    ),
    "store_migration_required": (
        "The stored schema version does not match what this TigerMem release expects. Run the migration command "
        "in the message, then reconnect. Do not delete the existing graph data."
    ),
    "store_not_started": (
        "The TigerGraph Savanna Cloud workgroup appears paused or starting up. Resume the workgroup in Savanna "
        "Cloud and wait for it to become ready, then reconnect. Do not switch the store to `sqlite` unless the "
        "user asks."
    ),
    "store_auth_failed": (
        "The TigerGraph credentials are missing or were rejected. Supply a valid token or secret with "
        "`TIGERMEM_TG_TOKEN` or `TIGERMEM_TG_SECRET` (or `token`/`secret` store options), then reconnect. "
        "Keep credentials out of source code and error reports."
    ),
    "plan_limit": (
        "The TigerGraph account reached a plan or quota limit, so a retry fails too. Tell the user: wait for "
        "the limit to reset, or change the plan."
    ),
    "unsupported_store_version": "Upgrade TigerGraph to at least the version named in the error, then reconnect.",
    "database_not_found": (
        "The graph named in the connection settings does not exist: the server has no graph of that name, "
        "or read-only mode found no store file to open. Correct `TIGERMEM_TG_GRAPH` or the database path, "
        "or ask the user to create that graph, then reconnect."
    ),
    "wrong_engine": (
        "The server does not match the configured store backend. Check which engine is running at the "
        "configured host and port, then correct the `store` setting or server address before reconnecting."
    ),
    "read_only_store": (
        "This store is read-only, so it refuses every write. Drop `read_only` and open the store again to write."
    ),
    "unsupported_read": (
        "This store does not support this read operation. Use retrieve, entities.get, neighbors, or find_path "
        "instead of a call that scans every row or runs raw Cypher."
    ),
    "inconsistent_snapshot": (
        "This store cannot read every row from one committed state, or the export ran inside a write on the same "
        "store. Stop every writer first, or wait for the write to finish, before exporting. Ask the user before "
        "setting `allow_inconsistent` while anything writes."
    ),
    "graph_unavailable": (
        "The TigerGraph graph is not registered, is paused, or this token cannot access it. Verify the workgroup "
        "state and permissions, then reconnect."
    ),
    "write_too_large": (
        "A write is larger than the store accepts. Split large property values or text, or the write into smaller "
        "calls. Do not cut data without asking the user."
    ),
    "write_conflict": (
        "A concurrent write conflicted and the SDK's own retries ran out. Run the same call again: ids are "
        "deterministic and inserts are upserts, so a retry does not duplicate anything."
    ),
    "store_busy": "The server timed out or was too busy to take the query. Run the same call again after a moment.",
    "connection_lost": (
        "The connection to the server dropped during the call, as when a load balancer, NAT, or firewall closes an "
        "idle connection or the server restarts. Run the same call again; it opens a new connection. When the message "
        "says the write may already be stored, read it back first and run it again only if it is missing."
    ),
    "llm_unavailable": (
        "The configured LLM provider or model is unavailable. Check provider configuration and credentials."
    ),
    "entity_not_found": "The requested entity id was not found in the active namespace. Check the id and namespace.",
    "relation_not_found": (
        "The requested relation id was not found in the active namespace. Check the id and namespace."
    ),
    "preference_not_found": (
        "The requested preference id was not found in the active namespace. Check the id and namespace."
    ),
    "decision_not_found": (
        "The requested decision id was not found in the active namespace. Check the id and namespace."
    ),
    "conflict": "The operation conflicts with current state. Review the message and existing resource before retrying.",
    "store_error": "The store reported an error. Check the message and store configuration, then retry if appropriate.",
    "transient_error": "A transient backend error occurred. Retry the operation; if it persists, check store health.",
    "validation_error": "The input failed validation. Use the message and field to correct the value.",
    "unsupported_operation": "This operation is not supported by the configured store or mode.",
    "unsupported_language": "The requested language is not supported. Use a supported language.",
    "unsupported_citation": "The requested citation format or source is not supported.",
    "unknown_relation_type": (
        "The relation type is not known to the schema. Check the schema or use a declared relation type."
    ),
    "unknown_property": "The property is not known to the schema. Check the schema or use a declared property.",
    "unknown_entity_type": (
        "The entity type is not known to the schema. Check the schema or use a declared entity type."
    ),
    "tigervector_not_configured": (
        "TigerVector is not configured for this graph. Configure a TigerGraph vector index before using vector search."
    ),
    "write_disabled": "Writes are disabled for this store or session.",
    "value_below_min": "The value is below the allowed minimum. Increase it to meet the constraint.",
    "value_above_max": "The value is above the allowed maximum. Reduce it to meet the constraint.",
    "internal_error": (
        "An unexpected error reached the CLI or MCP boundary and was not mapped to a specific code. The message "
        "keeps the original error with any credentials masked. Report it with the message if it persists."
    ),
}

WarningCode = Literal[
    "unknown_entity_type",
    "unknown_relation_type",
    "endpoint_type_violation",
    "missing_required_property",
    "property_type_mismatch",
    "property_rule_violation",
    "undeclared_property",
    "cardinality_violation",
    "contradiction",
    "contradiction_out_of_order",
    "relation_superseded",
    "relation_reasserted",
    "preference_superseded",
    "preference_value_changed",
    "dropped_off_schema",
    "entity_merged",
    "merge_self_loop",
    "certified_kept",
    "certified_dropped",
    "certified_deleted",
    "fact_retired_by_source",
    "placeholder_created",
    "duplicate_name",
    "rows_folded",
    "extraction_partial_failure",
    "dropped_reserved_relation",
    "prompts_ignored",
    "basic_extraction",
    "ner_extraction",
    "caseless_script",
    "source_skipped",
    "source_failed",
    "folder_conflict",
    "extraction_settings_changed",
    "source_unchanged",
    "grammar_missing",
    "credential_file_readable",
    "redacted",
    "quote_not_in_source",
    "outcome_in_alternatives",
    "stored_kept",
    "type_not_stored",
    "code_root_changed",
]

WARNING_HINTS: dict[str, str] = {
    "unknown_entity_type": (
        "An entity's type is not in the schema. Use a type the schema lists, or ask the user to add the type "
        "to the schema."
    ),
    "unknown_relation_type": (
        "A relation's type is not in the schema. Use a type the schema lists, or ask the user to add the type "
        "to the schema."
    ),
    "endpoint_type_violation": (
        "A relation endpoint is not one of the types the schema allows. Check the relation's direction and "
        "its endpoints."
    ),
    "missing_required_property": "A required property is absent or null. Add the property to the facts.",
    "property_type_mismatch": (
        "A property value does not match its declared type. Write the value as the declared type."
    ),
    "property_rule_violation": (
        "A property value breaks a rule its schema declares: `enum`, `minimum`, `maximum`, or `pattern`. Write a "
        "value the message allows, or ask the user to change the rule."
    ),
    "undeclared_property": (
        "A property is not declared on a type the schema marks `closed`. Use a declared property name, or ask "
        "the user to declare the property."
    ),
    "cardinality_violation": (
        "An entity has fewer relations of a type in this insert than the schema's `min_count`. Add the "
        "missing relations, or check the schema with the user."
    ),
    "contradiction": (
        "A relation breaks `max_count` against the graph, or a merge left opposite stances on one value, and "
        "both facts stay current. Decide which fact holds; when the newer one replaces the older, contradiction "
        "mode `supersede` retires the older."
    ),
    "contradiction_out_of_order": (
        "A relation just written ranks among the oldest at an endpoint, so it was stored as history, already "
        "invalidated. Check its `event_time` if it should be current."
    ),
    "relation_superseded": (
        "In `supersede` mode, a newer relation retired this one. The message names both ids. Nothing to fix "
        "unless the older fact still holds."
    ),
    "relation_reasserted": (
        "`relations.create` recreated a relation a contradiction retired, as its next revision. Nothing to "
        "fix if the fact holds again."
    ),
    "preference_superseded": (
        "An opposite stance on the same subject, key, and value retired a preference. The message names both ids. "
        "Nothing to fix unless the older stance still holds."
    ),
    "preference_value_changed": (
        "A preference gave a subject's key a new value, and the preferences with other values stay current; "
        "retrieve marks them as a conflict, newest first. Decide which holds: delete the older preference if the new "
        "value replaces it, or ask the user when no tool can delete it."
    ),
    "dropped_off_schema": (
        "In strict mode, `insert.text` dropped an extracted item that breaks the schema or references a "
        "dropped one. The item was not stored; insert it as facts that match the schema if it matters."
    ),
    "entity_merged": (
        "Entity resolution folded an entity into another. Use the survivor's id. Unmerge it if the two are "
        "different things."
    ),
    "merge_self_loop": (
        "A merge would have joined both ends of a relation, so the relation was dropped. Unmerging restores it."
    ),
    "stored_kept": (
        "An insert gave a stored record other values and the stored ones stayed, because a decision was written by "
        "hand and a source states others, the record changed after the facts were exported, or the `core` tool "
        "profile cannot change a stored decision. Ask the user which hold, and update the record if the insert was "
        "right."
    ),
    "certified_kept": (
        "A certified relation stayed current where a contradiction or a replaced source would have retired "
        "it. Ask the user whether the certification still holds."
    ),
    "certified_dropped": (
        "A write changed a certified relation, so its new revision is not certified. Ask the user to certify "
        "it again if it should be."
    ),
    "certified_deleted": (
        "A delete removed a certified relation. Ask the user whether the fact still holds, and create and certify it "
        "again if it does."
    ),
    "fact_retired_by_source": (
        "A replaced source no longer states a relation, preference, or decision, so it was retired, or marked "
        "reversed for a decision. Nothing to fix if the source changed on purpose."
    ),
    "outcome_in_alternatives": (
        "A decision listed its outcome among its alternatives, so that alternative was dropped. List only the "
        "entities not chosen in `alternative_entities`."
    ),
    "placeholder_created": (
        "With `placeholders`, a reference named an entity the graph did not hold, so a placeholder was stored under "
        "that id. Insert or create the entity with that id to fill it in."
    ),
    "duplicate_name": (
        "An entity was renamed to a name another entity of the same type already has, so a lookup by that name "
        "finds both. Merge them with `entities.merge` if they are one entity, or give one of them another name."
    ),
    "rows_folded": (
        "Differing entity or relation rows in one insert share an id, so they were stored as one and later "
        "properties won. Give each row its own `id` to keep them apart, or merge the rows yourself."
    ),
    "extraction_partial_failure": (
        "Some extraction calls or items failed, and the rest was inserted. The message names the failure, the "
        "source, and the chunk. Once the cause is fixed, run the same insert again: it extracts the incomplete "
        "version again, so the failed chunks are retried."
    ),
    "dropped_reserved_relation": (
        "A relation or decision step used a reserved type, so it was dropped. Use another relation type."
    ),
    "prompts_ignored": (
        "`instructions` and `prompts` were ignored, because extraction ran without an LLM. Configure an LLM "
        "for them to apply."
    ),
    "basic_extraction": (
        "Text was extracted with the built-in regex extractor, without an LLM. Configure an LLM when the graph matters."
    ),
    "ner_extraction": (
        "Text was extracted with spaCy NER, without an LLM (Python only). Configure an LLM when the graph matters."
    ),
    "caseless_script": (
        "The built-in regex extractor finds names by their capital letters, so it skipped text in a script without "
        "them, such as Chinese, Japanese, Arabic, or Hindi. Configure an LLM to extract names from that text."
    ),
    "source_skipped": (
        "`sync` skipped a directory or file that cannot be read, a file that is not valid UTF-8 or holds a NUL "
        "character, a new file that is empty, or a directory or file whose name is not valid UTF-8 or holds a "
        "control character, and left its sources as they are. Fix its permissions, save the file as UTF-8 text, add "
        "text to it, or rename it, or narrow `--glob` to leave a file out."
    ),
    "source_failed": (
        "`insert.sync` could not sync a source, so it was left as it is and `remove_missing` retired nothing in that "
        "call. The message names the source and the failure. Sync again once the cause is fixed."
    ),
    "folder_conflict": (
        "`remove_missing` retired nothing, because the folder's sources were synced from another directory with the "
        "same name that still exists, and two folders with the same name share their source ids. Sync one of them "
        "into its own namespace, or rename it. If you copied the folder rather than moved it, delete or rename the "
        "old copy first."
    ),
    "extraction_settings_changed": (
        "`insert.sync` extracted sources whose text had not changed again, because they were last extracted with "
        "other extraction settings, and what the new extraction no longer yields was retired. Sync a graph with the "
        "same settings everywhere: pin `extraction` on every host, to `regex` when Python and TypeScript share it, "
        "since spaCy runs only in Python. After a change you made on purpose, this shows once."
    ),
    "source_unchanged": (
        "`insert.text` made no extraction and no writes, because a current, complete version of its `source_id` "
        "already holds this exact text, with the same `event_time` and metadata, extracted with the same extraction "
        "settings. Pass `force` to extract it again."
    ),
    "grammar_missing": (
        "`code.index` skipped files because no grammar is installed for their language. The message names each such "
        'language with its file count. Install them with `pip install "tigermem[code]"` in Python, or '
        "`web-tree-sitter` and the grammar packages of your languages in TypeScript."
    ),
    "code_root_changed": (
        "`code.index` retired every file an earlier run indexed, as happens when the same code is indexed from a "
        "subfolder or as a `file://` URL, since paths are relative to the root. Index the root the earlier run used. "
        "Nothing to fix if the old files are gone on purpose."
    ),
    "credential_file_readable": (
        "A user config file that holds a credential can be read by other users on this machine. Run `chmod 600` on "
        "the file the warning names."
    ),
    "redacted": (
        "Text that looked like a secret, or a `<private>` block, was masked before it was stored or sent to the LLM. "
        "The message counts the masks; the values are not kept anywhere. If a masked span was not secret, ask the "
        "user whether to insert that text with `redact` off."
    ),
    "quote_not_in_source": (
        "An evidence quote was not in the text of the source it cites, so it was dropped and the relation was kept. "
        "Copy the quote word for word from the text and insert it again."
    ),
    "type_not_stored": (
        "No stored entity or relation has the type the call names, so nothing changed. Check the spelling against "
        "the closest stored type the message names, or list the types the graph holds."
    ),
}

_MCP_WARNING_HINTS: dict[str, str] = {
    "basic_extraction": (
        "Text was extracted with the built-in regex extractor, without an LLM. Pass the entities and relations you "
        "see in the text as `facts` to `insert_text`; nothing is extracted then."
    ),
    "ner_extraction": (
        "Text was extracted with spaCy NER, without an LLM (Python only). Pass the entities and relations you see in "
        "the text as `facts` to `insert_text`; nothing is extracted then."
    ),
    "caseless_script": (
        "The built-in regex extractor finds names by their capital letters, so it skipped text in a script without "
        "them, such as Chinese, Japanese, Arabic, or Hindi. Pass the entities and relations you see in the text as "
        "`facts` to `insert_text`; nothing is extracted then."
    ),
    "prompts_ignored": (
        "`instructions` and `prompts` were ignored, because extraction ran without an LLM. They apply only when the "
        "server has an LLM; ask the user to configure one, or pass the entities and relations you see in the text as "
        "`facts` to `insert_text`."
    ),
    "redacted": (
        "Text that looked like a secret, or a `<private>` block, was masked before it was stored or sent to the LLM. "
        "The message counts the masks; the values are not kept anywhere. The tools cannot turn redaction off; if a "
        "masked span was not secret, ask the user to restart the server with `--redact false`."
    ),
    "relation_reasserted": (
        "A write recreated a relation a contradiction retired, as its next revision. Nothing to fix if the fact "
        "holds again."
    ),
    "dropped_off_schema": (
        "In strict mode, an insert dropped an extracted item that breaks the schema or references a dropped one. The "
        "item was not stored; insert it as facts that match the schema if it matters."
    ),
    "merge_self_loop": (
        "A merge would have joined both ends of a relation, so the relation was dropped. Unmerge it with "
        "`unmerge_entity` to restore the relation."
    ),
    "duplicate_name": (
        "An entity was renamed to a name another entity of the same type already has, so a lookup by that name finds "
        "both. Merge them with `merge_entities` if they are one entity, or give one of them another name."
    ),
    "source_skipped": (
        "A sync skipped a directory or file that cannot be read, a file that is not valid UTF-8 or holds a NUL "
        "character, a new file that is empty, or a directory or file whose name is not valid UTF-8 or holds a "
        "control character, and left its sources as they are. Fix its permissions, save the file as UTF-8 text, add "
        "text to it, or rename it, or narrow `globs` to leave a file out."
    ),
    "source_failed": (
        "A source could not be synced, so it was left as it is and `remove_missing` retired nothing in that call. The "
        "message names the source and the failure. Sync again once the cause is fixed."
    ),
    "extraction_settings_changed": (
        "Sync extracted sources whose text had not changed again, because they were last extracted with other "
        "extraction settings, and what the new extraction no longer yields was retired. Sync a graph with the same "
        "settings everywhere: pin `extraction` on every host, to `regex` when Python and TypeScript share it, since "
        "spaCy runs only in Python. After a change you made on purpose, this shows once."
    ),
    "source_unchanged": (
        "The insert made no extraction and no writes, because a current, complete version of its `source_id` already "
        "holds this exact text, with the same `event_time` and metadata, extracted with the same extraction settings. "
        "Pass `force` to extract it again."
    ),
}

_CORE_WARNING_HINTS: dict[str, str] = {
    "contradiction": (
        "A relation breaks `max_count` against the graph, or a merge left opposite stances on one value, and "
        "both facts stay current. Decide which fact holds; the older fact stays current, and the user can restart "
        "the server with `--tools write` to retire it."
    ),
    "preference_value_changed": (
        "A preference gave a subject's key a new value, and the preferences with other values stay current; "
        "retrieve marks them as a conflict, newest first. Decide which holds; the older preference stays current, and "
        "the user can restart the server with `--tools write` to delete it."
    ),
    "entity_merged": (
        "Entity resolution folded an entity into another. Use the survivor's id. Unmerging needs the write tool "
        "profile: the user can restart the server with `--tools write` if the two are different things."
    ),
    "duplicate_name": (
        "An entity was renamed to a name another entity of the same type already has, so a lookup by that name finds "
        "both. Merging needs the write tool profile: the user can restart the server with `--tools write` if they "
        "are one entity, or give one of them another name."
    ),
    "merge_self_loop": (
        "A merge would have joined both ends of a relation, so the relation was dropped. Restoring the relation needs "
        "the write tool profile: the user can restart the server with `--tools write`."
    ),
}


def mcp_warning_hints(tools: str) -> dict[str, str]:
    """Return warning hints tailored for an MCP server's tool profile."""
    return {**WARNING_HINTS, **_MCP_WARNING_HINTS, **(_CORE_WARNING_HINTS if tools == "core" else {})}


DOCS_URL = "https://github.com/Srizdebnath/tigermem/blob/{ref}/docs/errors.md"


class TigerMemError(Exception):
    """Base exception for TigerMem with a stable error code and repair hint."""

    code: ErrorCode = "invalid_argument"
    field: str | None = None

    def __init__(
        self,
        message: str = "",
        *,
        code: ErrorCode | None = None,
        field: str | None = None,
        hint: str | None = None,
        retryable: bool | None = None,
    ) -> None:
        super().__init__(message)
        if code is not None:
            self.code = code
        if field is not None:
            self.field = field
        self._hint = hint
        self._retryable = retryable

    @property
    def hint(self) -> str:
        if self._hint is not None:
            return self._hint
        return HINTS[self.code]

    @property
    def retryable(self) -> bool:
        if self._retryable is not None:
            return self._retryable
        return isinstance(self, TransientError) or self.code == "llm_rate_limited"

    @property
    def docs(self) -> str:
        from . import __version__

        ref = "main" if "dev" in __version__ else f"v{__version__}"
        return f"{DOCS_URL.format(ref=ref)}#{self.code}"

    def to_dict(self) -> dict[str, Any]:
        payload: dict[str, Any] = {
            "error": str(self),
            "error_type": type(self).__name__,
            "code": self.code,
        }
        if self.field is not None:
            payload["field"] = self.field
        payload["hint"] = self.hint
        payload["retryable"] = self.retryable
        payload["docs"] = self.docs
        return payload


class ValidationError(TigerMemError):
    """Raised when input fails validation or violates a strict schema."""

    def __init__(
        self,
        message: str = "",
        *,
        code: ErrorCode | None = None,
        field: str | None = None,
        hint: str | None = None,
        retryable: bool | None = None,
        violations: list[SchemaViolation] | None = None,
    ) -> None:
        super().__init__(message, code=code, field=field, hint=hint, retryable=retryable)
        self.violations = violations or []

    def to_dict(self) -> dict[str, Any]:
        base = super().to_dict()
        if self.violations:
            base["violations"] = [v.model_dump() for v in self.violations]
        return base


class NotFoundError(TigerMemError):
    """Raised when a requested object does not exist in the active namespace."""

    code: ErrorCode = "not_found"

    def __init__(
        self,
        object_type: str,
        object_id: str,
        message: str | None = None,
        *,
        namespace: str | None = None,
        suggestion: str | None = None,
        code: ErrorCode | None = None,
        field: str | None = None,
        hint: str | None = None,
        retryable: bool | None = None,
    ) -> None:
        self.object_type = object_type
        self.object_id = object_id
        where = "" if namespace is None else f" in namespace {namespace!r}"
        guess = "" if suggestion is None else f"; did you mean {suggestion!r}?"
        super().__init__(
            message or f"{object_type} {object_id!r} does not exist{where}{guess}",
            code=code,
            field=field,
            hint=hint,
            retryable=retryable,
        )


class ConflictError(TigerMemError):
    """Raised when a write conflicts with existing stored state."""

    code: ErrorCode = "already_exists"

    def __init__(
        self,
        object_type: str,
        object_id: str,
        message: str | None = None,
        *,
        code: ErrorCode | None = None,
        field: str | None = None,
        hint: str | None = None,
        retryable: bool | None = None,
    ) -> None:
        self.object_type = object_type
        self.object_id = object_id
        super().__init__(
            message or f"{object_type} {object_id!r} already exists",
            code=code,
            field=field,
            hint=hint,
            retryable=retryable,
        )


class SetupError(TigerMemError):
    code: ErrorCode = "missing_package"


class ExtractionError(TigerMemError):
    code: ErrorCode = "extraction_failed"


class PromptTemplateError(TigerMemError):
    code: ErrorCode = "invalid_prompt_template"


class StoreError(TigerMemError):
    code: ErrorCode = "query_failed"


class TransientError(StoreError):
    code: ErrorCode = "write_conflict"


class InternalError(TigerMemError):
    code: ErrorCode = "internal_error"


CLOSED_MESSAGE = "this TigerMem is closed; create a new TigerMem to keep using the store"
CLOSED_WRITE_MESSAGE = (
    "this TigerMem was closed while a write was running and the write did not finish; run it again on a new TigerMem"
)
CLOSED_READ_MESSAGE = (
    "this TigerMem was closed while a read was running and the read did not finish; run it again on a new TigerMem"
)
LLM_HINT = "pass llm= to TigerMem (or set TIGERMEM_LLM_PROVIDER and TIGERMEM_LLM_MODEL and use TigerMem.from_env)"
EMBEDDER_HINT = "pass embedder= to TigerMem"
RERANK_EMBEDDER_HINT = "pass embedder= to TigerMem to rerank by embeddings"
STORE_CLOSED_MESSAGE = (
    "this store is closed because its last TigerMem closed or close() was called on it; open a new store"
)
TOKEN_HINT = "pass token= to TigerGraphStore (or set TIGERMEM_TG_TOKEN)"
STORE_TG_HINT = 'pass store="tigergraph" (or TIGERMEM_STORE=tigergraph)'
STORE_SQLITE_HINT = 'pass store="sqlite" (or TIGERMEM_STORE=sqlite)'
DECAY_HINT = "run maintenance.decay(dry_run=False) first"
RETYPE_HINT = "use entities.retype to change its type"
FIND_HINT = "to look one up by name, use entities.find"
KEY_SOURCES = "api_key in the llm config (or TIGERMEM_LLM_API_KEY)"


def stored_data_error(props: Mapping[str, Any], field: str = "doc", holds: str | None = None) -> StoreError:
    """Identify a malformed stored record without exposing its contents."""
    detail = "" if holds is None else f": {field} does not hold {holds}"
    return StoreError(
        f"stored document {props.get('id')!r} in namespace {props.get('ns')!r} is malformed{detail}",
        code="invalid_stored_data",
        field=field,
    )


def needs_llm(what: str) -> ValidationError:
    return ValidationError(f"{what} needs an LLM: {LLM_HINT}", code="llm_required")


def read_only_store(call: str) -> StoreError:
    return StoreError(f"this store is read-only and refuses {call}", code="read_only_store")


def missing_store(where: str, field: str) -> StoreError:
    return StoreError(
        f"{where}; read-only mode opens an existing store and never creates one",
        code="database_not_found",
        field=field,
    )


def unsupported_read(what: str) -> StoreError:
    return StoreError(f"this store cannot {what}", code="unsupported_read")


def inconsistent_snapshot(store: str, *, in_write: bool = False) -> StoreError:
    reason = (
        "inside a write on the same store; export after the write ends, or"
        if in_write
        else "from one committed state; stop every writer and"
    )
    return StoreError(
        f"{store} cannot export a snapshot {reason} pass allow_inconsistent to export anyway",
        code="inconsistent_snapshot",
        field="allow_inconsistent",
    )


def graph_unavailable(graph: str, reason: str) -> StoreError:
    return StoreError(f"TigerGraph graph {graph!r} {reason}", code="graph_unavailable", field="graph")


def internal_error(exc: BaseException, *uris: str | None) -> InternalError:
    return InternalError(redact_uris(f"{type(exc).__name__}: {exc}", *uris))


_SCHEME_RE = re.compile(r"[A-Za-z][A-Za-z0-9+.-]*://")
_AT_SIGNS = ("@", "\uff20", "\ufe6b")
_URL_RE = re.compile(r"(?<![A-Za-z0-9+.-])[A-Za-z][A-Za-z0-9+.-]*://[^\s\"'<>]+")
_PARAM_RE = re.compile(r"[?&#;]([^?&#;=\s'\"]*)=")
_PARAM_VALUE_RE = re.compile(r"(?:[^&#\s\"']|'(?=[^&#\s\"]))+")
_SECRET_NAME_RE = re.compile(r"(?:key|token|secret|password|passwd|pwd|signature|sig|auth|credential)s?$")
_BEARER_RE = re.compile(r"(?i)\b(bearer|basic)\s+[A-Za-z0-9._~+/=-]+")
_ENV_SECRET_RE = re.compile(
    r"(?i)\b(token|secret|password|passwd|pwd|api[_-]?key|authorization)\s*([=:])\s*(['\"]?)(?!bearer\b|basic\b)[^\s,'\";&}]+\3"
)

UNENCODED_USERINFO = (
    "the store URI has an unencoded character in its user or password; "
    "percent-encode it (/ as %2F, ? as %3F, # as %23, @ as %40, [ as %5B, ] as %5D)"
)


def split_scheme(uri: str) -> tuple[str, str]:
    """Split a URI into (scheme, rest) when prefixed by scheme://."""
    match = _SCHEME_RE.match(uri)
    return (uri[: match.end() - 3], uri[match.end() :]) if match else ("", uri)


def _uri_authority(uri: str) -> tuple[str, str]:
    rest = split_scheme(uri)[1]
    return rest, re.split(r"[/?#]", rest, maxsplit=1)[0]


def _nfkc_separator(authority: str) -> bool:
    return any(not c.isascii() and re.search(r"[/?#@:\[\]]", unicodedata.normalize("NFKC", c)) for c in authority)


def _uri_userinfo(uri: str) -> tuple[int, str]:
    rest, authority = _uri_authority(uri)
    end = max(authority.rfind(at) for at in _AT_SIGNS)
    return len(uri) - len(rest), authority[: max(end, 0)]


def require_encoded_userinfo(uri: str) -> None:
    """Reject a URI whose userinfo holds unencoded delimiters or NFKC separators."""
    rest, authority = _uri_authority(uri)
    userinfo = rest[: max(max(rest.rfind(at) for at in _AT_SIGNS), 0)]
    if re.search(r"[/?#\[\]]", userinfo) or authority.count("@") > 1 or _nfkc_separator(authority):
        raise ValidationError(UNENCODED_USERINFO, code="invalid_setting", field="uri")


def _mask_params(text: str) -> str:
    out: list[str] = []
    kept = 0
    scan = 0
    while found := _PARAM_RE.search(text, scan):
        scan = found.end()
        name = re.sub(r"[^a-z0-9]", "", unquote(found.group(1)).lower())
        if not _SECRET_NAME_RE.search(name):
            continue
        value = _PARAM_VALUE_RE.match(text, scan)
        if value:
            out.append(text[kept:scan])
            out.append("***")
            kept = value.end()
            scan = kept
    out.append(text[kept:])
    return "".join(out)


def mask_uri(uri: str) -> str:
    """Mask userinfo and credential query/fragment parameters in a URI."""
    start, userinfo = _uri_userinfo(uri)
    hidden = f"{uri[:start]}***{uri[start + len(userinfo) :]}" if userinfo else uri
    return _mask_params(hidden)


def redact_uri(text: str, uri: str | None) -> str:
    """Replace occurrences of a configured URI's credentials in text with ***."""
    if not uri:
        return text
    masked = mask_uri(uri)
    if masked == uri:
        return text
    for render in (repr, lambda s: json.dumps(s, ensure_ascii=False), str):
        text = text.replace(render(uri), render(masked))
    start, userinfo = _uri_userinfo(uri)
    if userinfo:
        at = uri[start + len(userinfo)]
        for form in (userinfo, repr(userinfo)[1:-1], json.dumps(userinfo, ensure_ascii=False)[1:-1]):
            text = text.replace(f"{form}{at}", f"***{at}")
    return text


def redact_urls(text: str) -> str:
    """Mask credentials in every scheme:// URI appearing in text."""
    return _URL_RE.sub(lambda m: mask_uri(m.group(0)), text)


def redact_uris(text: str, *uris: str | None) -> str:
    """Mask credentials for every supplied URI."""
    for uri in uris:
        text = redact_uri(text, uri)
    return text


def redact_secret(text: str, *secrets: str | None) -> str:
    """Redact URIs, bearer/basic auth headers, key=value secrets, and explicit secret values."""
    out = redact_urls(text)
    out = _BEARER_RE.sub(lambda m: f"{m.group(1)} ***", out)
    out = _ENV_SECRET_RE.sub(lambda m: f"{m.group(1)}{m.group(2)}{m.group(3)}***{m.group(3)}", out)
    for secret in secrets:
        if secret:
            out = out.replace(secret, "***")
    return out


_CONNECT_CODES = {
    errno.ECONNREFUSED: "connection refused",
    errno.ECONNRESET: "connection reset",
    errno.EHOSTUNREACH: "host unreachable",
    errno.ETIMEDOUT: "connection timed out",
}
_LOST_MARKERS = (
    "defunct connection",
    "closed by server",
    "connection reset",
    "socket closed unexpectedly",
    "broken pipe",
)
_CONNECT_MARKERS = ("couldn't connect", "failed to connect", "failed to establish", "connecting to")
_DROPPED_MARKERS = ("read econnreset", "write econnreset", "write epipe")
_LOOKUP_CODES = {socket.EAI_NONAME: "host not found", socket.EAI_AGAIN: "host lookup failed"}
_DANGLING_RE = re.compile(r":[\s.]*$")


def _connect_failure(exc: BaseException | None, seen: set[int]) -> str:
    if exc is None or id(exc) in seen:
        return ""
    seen.add(id(exc))
    codes = _LOOKUP_CODES if isinstance(exc, socket.gaierror) else _CONNECT_CODES
    code: int | None = errno.ECONNREFUSED if isinstance(exc, ConnectionRefusedError) else getattr(exc, "errno", None)
    reason = codes.get(code) if code is not None else None
    return reason or _connect_failure(exc.__cause__ or exc.__context__, seen)


def connection_reason(exc: BaseException) -> str:
    return _connect_failure(exc, set()) or error_reason(exc)


def connection_lost(exc: BaseException) -> bool:
    lowered = str(exc).lower()
    if any(k in lowered for k in _DROPPED_MARKERS):
        return True
    return any(k in lowered for k in _LOST_MARKERS) and not any(k in lowered for k in _CONNECT_MARKERS)


def error_reason(exc: BaseException) -> str:
    seen: set[int] = set()

    def reason(err: BaseException | None) -> str:
        if err is None or id(err) in seen:
            return ""
        seen.add(id(err))
        text = " ".join(str(err).split())
        head = text.rstrip(" .:;,")
        if head and not _DANGLING_RE.search(text):
            return head
        inner = _connect_failure(err, set()) or reason(err.__cause__ or err.__context__)
        return f"{head}: {inner}" if head and inner else head or inner

    return reason(exc) or type(exc).__name__


def escape_controls(text: str) -> str:
    """Render control, surrogate, and bidi/format characters as backslash escapes."""
    out: list[str] = []
    for ch in text:
        if ch == "\n":
            out.append("\\n")
        elif ch == "\r":
            out.append("\\r")
        elif ch == "\t":
            out.append("\\t")
        else:
            point = ord(ch)
            if (
                point < 0x20
                or 0x7F <= point <= 0x9F
                or 0xD800 <= point <= 0xDFFF
                or 0x200B <= point <= 0x200F
                or 0x202A <= point <= 0x202E
                or 0x2066 <= point <= 0x2069
                or point == 0xFEFF
            ):
                out.append(f"\\x{point:02x}" if point < 0x100 else f"\\u{point:04x}")
            else:
                out.append(ch)
    return "".join(out)
