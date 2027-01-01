export const HINTS = {
  invalid_argument:
    "An argument, input field, or option has an invalid value. Use the message and `field` to locate it and supply the required type, format, or range.",
  unknown_key:
    "The call does not accept the key or option named in the message. Rename it to the `did you mean` suggestion when present; otherwise check the accepted keys for that call. Preserve the intended value.",
  credential_in_project:
    "Keep raw credentials out of project files. Pass --global to write the entry, with the credential in its `env`, to your private user config. For the login or the LLM key, --auth-env NAME or --llm-api-key-env NAME writes only the name of the variable that holds it.",
  invalid_setting:
    "A graph setting is missing or invalid. Correct the setting named by the message or `field` in the graph options, CLI flag, or corresponding `TIGERMEM_*` environment variable, then reconnect.",
  llm_required:
    "The call needs an LLM and none is configured. Configure one: the `llm` option, or `--llm-provider` and `--llm-model` in the CLI and MCP server. Do not lower `level` or turn the feature off to avoid the LLM unless the user asks.",
  embedder_required:
    "The `embeddings` seeds or rerank tier needs an embedder. Pass one with the SDK's `embedder` option. The CLI and MCP server cannot take one: there, ask the user before you use the tier the message names instead.",
  schema_required:
    "Strict schema mode, exporting the schema, or suggesting what it lacks needs a schema. Pass one: the `schema` option, or `--schema` when you start the CLI or MCP server. Or store one in the namespace, which a graph or server opened later without a schema loads: the first write of a graph opened with a schema stores it. Do not switch to schema mode `warn` unless the user asks.",
  schema_violation:
    "The write contains facts that do not match the strict schema. Correct the types, properties, endpoints, or relation counts identified in the message and retry the write. Ask the user before changing the schema or its mode.",
  schema_outdated:
    "A newer schema version is stored in the namespace, and this graph's older schema would replace it, so the write was refused. Open the graph with the stored schema or a newer version of it, or without a schema to use the stored one. Ask the user before lowering the stored schema's version.",
  immutable_identity:
    "The change touches a field that is part of the object's id: an entity's type, a relation's endpoints and type, or a preference's subject, stance, key, and value. Change an entity's type with `entities.retype` (CLI `entity retype`, MCP `retype_entity`). For a relation or preference, create a new one instead of updating this one.",
  external_id_conflict:
    "Two mentions of one entity id carry different values for an external id key. External ids are an entity's stable handles, so a disagreement means they are not the same entity. Give the mentions separate ids or names, or correct the external id that is wrong. Do not drop the external id to make the write pass.",
  unknown_reference:
    "An entity or relation id in the input does not exist in the active namespace. Correct the referenced id or namespace, or create the referenced object first when supported by the facts.",
  relation_certified:
    "A certified relation blocks the change. Certification is a person's sign-off, so ask the user before uncertifying it. Do not uncertify it yourself to make the call pass.",
  relation_invalidated:
    "The relation was invalidated (superseded or retired). Act on its current version. Create it again only when the facts say it holds again.",
  preference_invalidated:
    "The preference was superseded by its opposite stance. Act on the current preference. Create it again only when the facts say it holds again.",
  merge_reverted: "The merge was already reverted. There is nothing left to undo.",
  merge_order:
    "A later merge moved what this merge wrote. Unmerge the later merge named in the message first, then this one.",
  unfinished_move:
    "An earlier merge or retype of this entity stopped part way, so its facts are split between two ids. Run the call named in the message again to finish it, then run this one.",
  invalid_cursor:
    "The cursor is malformed or does not match this listing. Restart the listing without a cursor, then pass its returned `next_cursor` unchanged with the same filters.",
  invalid_resolver_decision:
    "A custom entity resolver returned a bad decision. Return a `ResolutionDecision` whose target is one of the offered entities, with a confidence and a reason.",
  unbound_variable:
    "The query plan uses a variable that its `nodes` and `relations` do not declare. Declare it there, or use one of the variables the message lists.",
  unsupported_plan:
    "A query plan reads one node, or one relation between two different nodes, and only the fields the message lists. Reshape the plan, or use `neighbors`, `find_path`, or `retrieve` for a longer path.",
  read_only_query:
    "`run_cypher` and `query --read-only` run a single read. Write through the typed tools or commands instead. Do not reword the query to get a write past the guard.",
  remote_code_disabled:
    "This MCP server does not fetch remote git URLs. Index a directory inside the server's working directory instead, or ask the user to restart the server with `--allow-remote-code` or `TIGERMEM_ALLOW_REMOTE_CODE=1`.",
  profile_required:
    "This MCP server's tool profile does not allow the argument named by `field`. Leave the argument out, or ask the user to restart the server with the `--tools` profile the message names or `TIGERMEM_TOOLS`.",
  tool_not_served:
    "This MCP server leaves the tool out on purpose: it is read-only, or it keeps every session in one namespace. Do not retry the call under another name; use the tools it lists, or ask the user to restart the server with the flag the message names.",
  cypher_query_limit:
    "Shorten the Cypher statement or reduce its delimiter nesting before trying again.",
  cypher_run_limit:
    "The raw Cypher query ran past its `timeout` or returned more rows than its `max_rows` cap or the server's own result cap, so it was stopped. Narrow it with a WHERE filter, a LIMIT, or an aggregate, then run it again. Ask the user before you raise `timeout` or `max_rows`.",
  scan_too_large:
    "The duplicate scan would compare more same-type name and alias pairs than `max_comparisons` allows, so it did not start. Pass `type` to scan one type and the types it may merge with. Ask the user before you raise `max_comparisons`: the scan time grows with the square of the largest type's size.",
  delete_limit:
    "The prune would remove more entities and relations than `max_delete` allows, so it removed nothing. Review its dry run and narrow the criteria, such as an earlier `older_than` or `types`. Ask the user before you raise `max_delete`.",
  missing_package:
    "An optional package is not installed. Run the install command in the message, or ask the user to.",
  outdated_package:
    "An optional package is older than TigerMem needs. Run the upgrade command in the message, or ask the user to.",
  not_found:
    "The requested object id was not found in the active namespace. Check the id and namespace in the message; use the `did you mean` id when present, or list objects in that namespace to find the correct id. Do not create a placeholder to bypass the error.",
  already_exists:
    "An object with this id already exists, or a property rename's new key is already set on an entity. Update the object, or insert it, which upserts; for a property, pick a key no entity of the type has, or drop that key first. When a retype or rename lands on a taken id, merge the two entities, or pick another type or name.",
  extraction_failed:
    "LLM extraction failed. The message carries the first failure. Check the LLM settings and the provider, then run the insert again.",
  llm_rate_limited:
    "The LLM provider rate limited the calls or was overloaded, so every call failed. Wait a minute and run the same call again. If it keeps happening, lower the LLM `concurrency` or set `requests_per_minute`.",
  llm_auth_failed:
    "The LLM provider got no API key, or rejected it. Pass `api_key` in the LLM config, or set `TIGERMEM_LLM_API_KEY` or the provider's own variable. Do not write the key into source code.",
  llm_model_not_found:
    "The provider does not know the model. Check the model name and the provider.",
  invalid_llm_output:
    "The model, or a custom LLM client, returned output that does not match the pass's schema, or a reply cut off at `max_tokens`. Raise `max_tokens`, use another model, or fix the client.",
  invalid_prompt_template:
    "A prompt template is malformed. Keep `{text}` in the user template and use no placeholder other than `{text}` and `{instructions}`.",
  query_failed:
    "The backend rejected a query. The message keeps the engine's reason. Check any Cypher you passed yourself.",
  inexact_value:
    "The backend driver cannot return a result value exactly. Cast the column in the query to a string for integers beyond 2^53 or wide decimals. Do not drop the column to make the call pass.",
  invalid_stored_data:
    "A stored node or edge is malformed. Repair the document identified by the message in its namespace before reading it again.",
  graph_closed:
    "This graph instance has been closed and cannot be reused. Create a new store and graph instance before making another call.",
  store_closed:
    "This store instance has been closed because the last TigerMem using it closed or close() was called on the store. Open a new store for the next graph; do not reuse the closed store.",
  store_unreachable:
    "The connection to the backend failed. Check the host, port, and reason in the message, verify the TigerGraph Savanna Cloud workgroup is running and reachable from this process, and correct the address or network access before retrying.",
  store_locked:
    "Another process has the local database file open. Stop that process or use a different database path, then open the store again. Do not delete database files to release the lock.",
  store_migration_required:
    "The stored schema version does not match what this TigerMem release expects. Run the migration command in the message, then reconnect. Do not delete the existing graph data.",
  store_not_started:
    "The TigerGraph Savanna Cloud workgroup appears paused or starting up. Resume the workgroup in Savanna Cloud and wait for it to become ready, then reconnect. Do not switch the store to `sqlite` unless the user asks.",
  store_auth_failed:
    "The TigerGraph credentials are missing or were rejected. Supply a valid token or secret with `TIGERMEM_TG_TOKEN` or `TIGERMEM_TG_SECRET` (or `token`/`secret` store options), then reconnect. Keep credentials out of source code and error reports.",
  plan_limit:
    "The TigerGraph account reached a plan or quota limit, so a retry fails too. Tell the user: wait for the limit to reset, or change the plan.",
  unsupported_store_version:
    "Upgrade TigerGraph to at least the version named in the error, then reconnect.",
  database_not_found:
    "The graph named in the connection settings does not exist: the server has no graph of that name, or read-only mode found no store file to open. Correct `TIGERMEM_TG_GRAPH` or the database path, or ask the user to create that graph, then reconnect.",
  wrong_engine:
    "The server does not match the configured store backend. Check which engine is running at the configured host and port, then correct the `store` setting or server address before reconnecting.",
  read_only_store:
    "This store is read-only, so it refuses every write. Drop `read_only` and open the store again to write.",
  unsupported_read:
    "This store does not support this read operation. Use retrieve, entities.get, neighbors, or find_path instead of a call that scans every row or runs raw Cypher.",
  inconsistent_snapshot:
    "This store cannot read every row from one committed state, or the export ran inside a write on the same store. Stop every writer first, or wait for the write to finish, before exporting. Ask the user before setting `allow_inconsistent` while anything writes.",
  graph_unavailable:
    "The TigerGraph graph is not registered, is paused, or this token cannot access it. Verify the workgroup state and permissions, then reconnect.",
  write_too_large:
    "A write is larger than the store accepts. Split large property values or text, or the write into smaller calls. Do not cut data without asking the user.",
  write_conflict:
    "A concurrent write conflicted and the SDK's own retries ran out. Run the same call again: ids are deterministic and inserts are upserts, so a retry does not duplicate anything.",
  store_busy:
    "The server timed out or was too busy to take the query. Run the same call again after a moment.",
  connection_lost:
    "The connection to the server dropped during the call, as when a load balancer, NAT, or firewall closes an idle connection or the server restarts. Run the same call again; it opens a new connection. When the message says the write may already be stored, read it back first and run it again only if it is missing.",
  internal_error:
    "An unexpected error reached the CLI or MCP boundary and was not mapped to a specific code. The message keeps the original error with any credentials masked. Report it with the message if it persists.",
  invalid_input:
    "An input field or option has an invalid value. Use the message and `field` to locate it and supply the required type, format, or range.",
  llm_unavailable:
    "The configured LLM provider or model is unavailable. Check provider configuration and credentials.",
  entity_not_found:
    "The requested entity id was not found in the active namespace. Check the id and namespace.",
  relation_not_found:
    "The requested relation id was not found in the active namespace. Check the id and namespace.",
  preference_not_found:
    "The requested preference id was not found in the active namespace. Check the id and namespace.",
  decision_not_found:
    "The requested decision id was not found in the active namespace. Check the id and namespace.",
  conflict:
    "The operation conflicts with current state. Review the message and existing resource before retrying.",
  store_error:
    "The store reported an error. Check the message and store configuration, then retry if appropriate.",
  transient_error:
    "A transient backend error occurred. Retry the operation; if it persists, check store health.",
  validation_error: "The input failed validation. Use the message and field to correct the value.",
  unsupported_operation: "This operation is not supported by the configured store or mode.",
  unsupported_language: "The requested language is not supported. Use a supported language.",
  unsupported_citation: "The requested citation format or source is not supported.",
  unknown_relation_type:
    "The relation type is not known to the schema. Check the schema or use a declared relation type.",
  unknown_property:
    "The property is not known to the schema. Check the schema or use a declared property.",
  unknown_entity_type:
    "The entity type is not known to the schema. Check the schema or use a declared entity type.",
  tigervector_not_configured:
    "TigerVector is not configured for this graph. Configure a TigerGraph vector index before using vector search.",
  write_disabled: "Writes are disabled for this store or session.",
  value_below_min: "The value is below the allowed minimum. Increase it to meet the constraint.",
  value_above_max: "The value is above the allowed maximum. Reduce it to meet the constraint.",
} as const;

export type ErrorCode = keyof typeof HINTS;

export const WARNING_HINTS: Readonly<Record<string, string>> = {
  unknown_entity_type:
    "An entity's type is not in the schema. Use a type the schema lists, or ask the user to add the type to the schema.",
  unknown_relation_type:
    "A relation's type is not in the schema. Use a type the schema lists, or ask the user to add the type to the schema.",
  endpoint_type_violation:
    "A relation endpoint is not one of the types the schema allows. Check the relation's direction and its endpoints.",
  missing_required_property:
    "A required property is absent or null. Add the property to the facts.",
  property_type_mismatch:
    "A property value does not match its declared type. Write the value as the declared type.",
  property_rule_violation:
    "A property value breaks a rule its schema declares: `enum`, `minimum`, `maximum`, or `pattern`. Write a value the message allows, or ask the user to change the rule.",
  undeclared_property:
    "A property is not declared on a type the schema marks `closed`. Use a declared property name, or ask the user to declare the property.",
  cardinality_violation:
    "An entity has fewer relations of a type in this insert than the schema's `min_count`. Add the missing relations, or check the schema with the user.",
  contradiction:
    "A relation breaks `max_count` against the graph, or a merge left opposite stances on one value, and both facts stay current. Decide which fact holds; when the newer one replaces the older, contradiction mode `supersede` retires the older.",
  contradiction_out_of_order:
    "A relation just written ranks among the oldest at an endpoint, so it was stored as history, already invalidated. Check its `event_time` if it should be current.",
  relation_superseded:
    "In `supersede` mode, a newer relation retired this one. The message names both ids. Nothing to fix unless the older fact still holds.",
  relation_reasserted:
    "`relations.create` recreated a relation a contradiction retired, as its next revision. Nothing to fix if the fact holds again.",
  preference_superseded:
    "An opposite stance on the same subject, key, and value retired a preference. The message names both ids. Nothing to fix unless the older stance still holds.",
  preference_value_changed:
    "A preference gave a subject's key a new value, and the preferences with other values stay current; retrieve marks them as a conflict, newest first. Decide which holds: delete the older preference if the new value replaces it, or ask the user when no tool can delete it.",
  dropped_off_schema:
    "In strict mode, `insert.text` dropped an extracted item that breaks the schema or references a dropped one. The item was not stored; insert it as facts that match the schema if it matters.",
  entity_merged:
    "Entity resolution folded an entity into another. Use the survivor's id. Unmerge it if the two are different things.",
  merge_self_loop:
    "A merge would have joined both ends of a relation, so the relation was dropped. Unmerging restores it.",
  stored_kept:
    "An insert gave a stored record other values and the stored ones stayed, because a decision was written by hand and a source states others, the record changed after the facts were exported, or the `core` tool profile cannot change a stored decision. Ask the user which hold, and update the record if the insert was right.",
  certified_kept:
    "A certified relation stayed current where a contradiction or a replaced source would have retired it. Ask the user whether the certification still holds.",
  certified_dropped:
    "A write changed a certified relation, so its new revision is not certified. Ask the user to certify it again if it should be.",
  certified_deleted:
    "A delete removed a certified relation. Ask the user whether the fact still holds, and create and certify it again if it does.",
  fact_retired_by_source:
    "A replaced source no longer states a relation, preference, or decision, so it was retired, or marked reversed for a decision. Nothing to fix if the source changed on purpose.",
  outcome_in_alternatives:
    "A decision listed its outcome among its alternatives, so that alternative was dropped. List only the entities not chosen in `alternative_entities`.",
  placeholder_created:
    "With `placeholders`, a reference named an entity the graph did not hold, so a placeholder was stored under that id. Insert or create the entity with that id to fill it in.",
  duplicate_name:
    "An entity was renamed to a name another entity of the same type already has, so a lookup by that name finds both. Merge them with `entities.merge` if they are one entity, or give one of them another name.",
  rows_folded:
    "Differing entity or relation rows in one insert share an id, so they were stored as one and later properties won. Give each row its own `id` to keep them apart, or merge the rows yourself.",
  extraction_partial_failure:
    "Some extraction calls or items failed, and the rest was inserted. The message names the failure, the source, and the chunk. Once the cause is fixed, run the same insert again: it extracts the incomplete version again, so the failed chunks are retried.",
  dropped_reserved_relation:
    "A relation or decision step used a reserved type, so it was dropped. Use another relation type.",
  prompts_ignored:
    "`instructions` and `prompts` were ignored, because extraction ran without an LLM. Configure an LLM for them to apply.",
  basic_extraction:
    "Text was extracted with the built-in regex extractor, without an LLM. Configure an LLM when the graph matters.",
  ner_extraction:
    "Text was extracted with spaCy NER, without an LLM (Python only). Configure an LLM when the graph matters.",
  caseless_script:
    "The built-in regex extractor finds names by their capital letters, so it skipped text in a script without them, such as Chinese, Japanese, Arabic, or Hindi. Configure an LLM to extract names from that text.",
  source_skipped:
    "`sync` skipped a directory or file that cannot be read, a file that is not valid UTF-8 or holds a NUL character, a new file that is empty, or a directory or file whose name is not valid UTF-8 or holds a control character, and left its sources as they are. Fix its permissions, save the file as UTF-8 text, add text to it, or rename it, or narrow `--glob` to leave a file out.",
  source_failed:
    "`insert.sync` could not sync a source, so it was left as it is and `remove_missing` retired nothing in that call. The message names the source and the failure. Sync again once the cause is fixed.",
  folder_conflict:
    "`remove_missing` retired nothing, because the folder's sources were synced from another directory with the same name that still exists, and two folders with the same name share their source ids. Sync one of them into its own namespace, or rename it. If you copied the folder rather than moved it, delete or rename the old copy first.",
  extraction_settings_changed:
    "`insert.sync` extracted sources whose text had not changed again, because they were last extracted with other extraction settings, and what the new extraction no longer yields was retired. Sync a graph with the same settings everywhere: pin `extraction` on every host, to `regex` when Python and TypeScript share it, since spaCy runs only in Python. After a change you made on purpose, this shows once.",
  source_unchanged:
    "`insert.text` made no extraction and no writes, because a current, complete version of its `source_id` already holds this exact text, with the same `event_time` and metadata, extracted with the same extraction settings. Pass `force` to extract it again.",
  grammar_missing:
    '`code.index` skipped files because no grammar is installed for their language. The message names each such language with its file count. Install them with `pip install "tigermem[code]"` in Python, or `web-tree-sitter` and the grammar packages of your languages in TypeScript.',
  code_root_changed:
    "`code.index` retired every file an earlier run indexed, as happens when the same code is indexed from a subfolder or as a `file://` URL, since paths are relative to the root. Index the root the earlier run used. Nothing to fix if the old files are gone on purpose.",
  credential_file_readable:
    "A user config file that holds a credential can be read by other users on this machine. Run `chmod 600` on the file the warning names.",
  redacted:
    "Text that looked like a secret, or a `<private>` block, was masked before it was stored or sent to the LLM. The message counts the masks; the values are not kept anywhere. If a masked span was not secret, ask the user whether to insert that text with `redact` off.",
  quote_not_in_source:
    "An evidence quote was not in the text of the source it cites, so it was dropped and the relation was kept. Copy the quote word for word from the text and insert it again.",
  type_not_stored:
    "No stored entity or relation has the type the call names, so nothing changed. Check the spelling against the closest stored type the message names, or list the types the graph holds.",
};

export type WarningCode = keyof typeof WARNING_HINTS;

const MCP_WARNING_HINTS: Readonly<Record<string, string>> = {
  basic_extraction:
    "Text was extracted with the built-in regex extractor, without an LLM. Pass the entities and relations you see in the text as `facts` to `insert_text`; nothing is extracted then.",
  ner_extraction:
    "Text was extracted with spaCy NER, without an LLM (Python only). Pass the entities and relations you see in the text as `facts` to `insert_text`; nothing is extracted then.",
  caseless_script:
    "The built-in regex extractor finds names by their capital letters, so it skipped text in a script without them, such as Chinese, Japanese, Arabic, or Hindi. Pass the entities and relations you see in the text as `facts` to `insert_text`; nothing is extracted then.",
  prompts_ignored:
    "`instructions` and `prompts` were ignored, because extraction ran without an LLM. They apply only when the server has an LLM; ask the user to configure one, or pass the entities and relations you see in the text as `facts` to `insert_text`.",
  redacted:
    "Text that looked like a secret, or a `<private>` block, was masked before it was stored or sent to the LLM. The message counts the masks; the values are not kept anywhere. The tools cannot turn redaction off; if a masked span was not secret, ask the user to restart the server with `--redact false`.",
  relation_reasserted:
    "A write recreated a relation a contradiction retired, as its next revision. Nothing to fix if the fact holds again.",
  dropped_off_schema:
    "In strict mode, an insert dropped an extracted item that breaks the schema or references a dropped one. The item was not stored; insert it as facts that match the schema if it matters.",
  merge_self_loop:
    "A merge would have joined both ends of a relation, so the relation was dropped. Unmerge it with `unmerge_entity` to restore the relation.",
  duplicate_name:
    "An entity was renamed to a name another entity of the same type already has, so a lookup by that name finds both. Merge them with `merge_entities` if they are one entity, or give one of them another name.",
  source_skipped:
    "A sync skipped a directory or file that cannot be read, a file that is not valid UTF-8 or holds a NUL character, a new file that is empty, or a directory or file whose name is not valid UTF-8 or holds a control character, and left its sources as they are. Fix its permissions, save the file as UTF-8 text, add text to it, or rename it, or narrow `globs` to leave a file out.",
  source_failed:
    "A source could not be synced, so it was left as it is and `remove_missing` retired nothing in that call. The message names the source and the failure. Sync again once the cause is fixed.",
  extraction_settings_changed:
    "Sync extracted sources whose text had not changed again, because they were last extracted with other extraction settings, and what the new extraction no longer yields was retired. Sync a graph with the same settings everywhere: pin `extraction` on every host, to `regex` when Python and TypeScript share it, since spaCy runs only in Python. After a change you made on purpose, this shows once.",
  source_unchanged:
    "The insert made no extraction and no writes, because a current, complete version of its `source_id` already holds this exact text, with the same `event_time` and metadata, extracted with the same extraction settings. Pass `force` to extract it again.",
};

const CORE_WARNING_HINTS: Readonly<Record<string, string>> = {
  contradiction:
    "A relation breaks `max_count` against the graph, or a merge left opposite stances on one value, and both facts stay current. Decide which fact holds; the older fact stays current, and the user can restart the server with `--tools write` to retire it.",
  preference_value_changed:
    "A preference gave a subject's key a new value, and the preferences with other values stay current; retrieve marks them as a conflict, newest first. Decide which holds; the older preference stays current, and the user can restart the server with `--tools write` to delete it.",
  entity_merged:
    "Entity resolution folded an entity into another. Use the survivor's id. Unmerging needs the write tool profile: the user can restart the server with `--tools write` if the two are different things.",
  duplicate_name:
    "An entity was renamed to a name another entity of the same type already has, so a lookup by that name finds both. Merging needs the write tool profile: the user can restart the server with `--tools write` if they are one entity, or give one of them another name.",
  merge_self_loop:
    "A merge would have joined both ends of a relation, so the relation was dropped. Restoring the relation needs the write tool profile: the user can restart the server with `--tools write`.",
};

export function mcpWarningHints(tools: string): Record<string, string> {
  return {
    ...WARNING_HINTS,
    ...MCP_WARNING_HINTS,
    ...(tools === "core" ? CORE_WARNING_HINTS : {}),
  };
}

export const STORE_CLOSED_MESSAGE =
  "this store is closed because its last TigerMem closed or close() was called on it; open a new store";
export const CLOSED_MESSAGE =
  "this TigerMem is closed; create a new TigerMem to keep using the store";
export const CLOSED_WRITE_MESSAGE =
  "this TigerMem was closed while a write was running and the write did not finish; run it again on a new TigerMem";
export const CLOSED_READ_MESSAGE =
  "this TigerMem was closed while a read was running and the read did not finish; run it again on a new TigerMem";
export const LLM_HINT =
  "pass llm= to TigerMem (or set TIGERMEM_LLM_PROVIDER and TIGERMEM_LLM_MODEL and use TigerMem.from_env)";
export const EMBEDDER_HINT = "pass embedder= to TigerMem";
export const RERANK_EMBEDDER_HINT = "pass embedder= to TigerMem to rerank by embeddings";
export const TOKEN_HINT = "pass token= to TigerGraphStore (or set TIGERMEM_TG_TOKEN)";
export const FIND_HINT = "to look one up by name, use entities.find";
export const RETYPE_HINT = "use entities.retype to change its type";
export const DECAY_HINT = "run maintenance.decay(dry_run=False) first";

export const VERSION = "0.1.3";
const DOCS_URL = "https://github.com/Srizdebnath/tigermem/blob/{ref}/docs/errors.md";

export interface ErrorOptions {
  code?: ErrorCode | undefined;
  field?: string | null | undefined;
  hint?: string | null | undefined;
  retryable?: boolean | null | undefined;
}

export class TigerMemError extends Error {
  code: ErrorCode;
  field: string | null;
  private readonly customHint: string | null;
  private readonly customRetryable: boolean | null;

  constructor(message = "", options: ErrorOptions = {}) {
    super(message);
    this.name = new.target.name;
    this.code = options.code ?? "invalid_argument";
    this.field = options.field ?? null;
    this.customHint = options.hint ?? null;
    this.customRetryable = options.retryable ?? null;
  }

  get hint(): string {
    return this.customHint ?? HINTS[this.code];
  }

  get retryable(): boolean {
    if (this.customRetryable !== null) return this.customRetryable;
    return this instanceof TransientError || this.code === "llm_rate_limited";
  }

  get docs(): string {
    const ref = VERSION.includes("dev") ? "main" : `v${VERSION}`;
    return `${DOCS_URL.replace("{ref}", ref)}#${this.code}`;
  }

  toDict(): Record<string, unknown> {
    const out: Record<string, unknown> = {
      error: this.message,
      error_type: this.name,
      code: this.code,
    };
    if (this.field !== null) {
      out.field = this.field;
    }
    out.hint = this.hint;
    out.retryable = this.retryable;
    out.docs = this.docs;
    return out;
  }
}

export interface SchemaViolationLike {
  code: string;
  message: string;
  target_type?: string | null;
  target_id?: string | null;
  field?: string | null;
  value?: unknown;
}

export class ValidationError extends TigerMemError {
  violations: SchemaViolationLike[];

  constructor(message = "", options: ErrorOptions & { violations?: SchemaViolationLike[] } = {}) {
    super(message, options);
    this.violations = options.violations ?? [];
  }

  override toDict(): Record<string, unknown> {
    const base = super.toDict();
    if (this.violations.length > 0) {
      base.violations = this.violations;
    }
    return base;
  }
}

export class NotFoundError extends TigerMemError {
  objectType: string;
  objectId: string;

  constructor(
    objectType: string,
    objectId?: string | (ErrorOptions & { namespace?: string; suggestion?: string }),
    message?: string,
    options: ErrorOptions & { namespace?: string; suggestion?: string } = {},
  ) {
    if (typeof objectId === "object" && objectId !== null) {
      super(objectType, { code: objectId.code ?? "not_found", field: objectId.field });
      this.objectType = "";
      this.objectId = "";
      return;
    }
    const oid = objectId ?? "";
    const where = options.namespace ? ` in namespace '${options.namespace}'` : "";
    const guess = options.suggestion ? `; did you mean '${options.suggestion}'?` : "";
    super(message ?? `${objectType} '${oid}' does not exist${where}${guess}`, {
      code: options.code ?? "not_found",
      field: options.field,
    });
    this.objectType = objectType;
    this.objectId = oid;
  }
}

export class ConflictError extends TigerMemError {
  objectType: string;
  objectId: string;

  constructor(
    objectType: string,
    objectId?: string | ErrorOptions,
    message?: string,
    options: ErrorOptions = {},
  ) {
    if (typeof objectId === "object" && objectId !== null) {
      super(objectType, { code: objectId.code ?? "already_exists", field: objectId.field });
      this.objectType = "";
      this.objectId = "";
      return;
    }
    const oid = objectId ?? "";
    super(message ?? `${objectType} '${oid}' already exists`, {
      code: options.code ?? "already_exists",
      field: options.field,
    });
    this.objectType = objectType;
    this.objectId = oid;
  }
}

export class SetupError extends TigerMemError {
  constructor(message = "", options: ErrorOptions = {}) {
    super(message, { code: options.code ?? "missing_package", field: options.field });
  }
}

export class ExtractionError extends TigerMemError {
  constructor(message = "", options: ErrorOptions = {}) {
    super(message, { code: options.code ?? "extraction_failed", field: options.field });
  }
}

export class PromptTemplateError extends TigerMemError {
  constructor(message = "", options: ErrorOptions = {}) {
    super(message, { code: options.code ?? "invalid_prompt_template", field: options.field });
  }
}

export class StoreError extends TigerMemError {
  constructor(message = "", options: ErrorOptions = {}) {
    super(message, { code: options.code ?? "query_failed", field: options.field });
  }
}

export class TransientError extends StoreError {
  constructor(message = "", options: ErrorOptions = {}) {
    super(message, { code: options.code ?? "write_conflict", field: options.field });
  }
}

export class InternalError extends TigerMemError {
  constructor(message = "", options: ErrorOptions = {}) {
    super(message, { code: options.code ?? "internal_error", field: options.field });
  }
}

export function storedDataError(
  props: Readonly<Record<string, unknown>>,
  field = "doc",
  holds?: string,
): StoreError {
  const detail = holds ? `: ${field} does not hold ${holds}` : "";
  return new StoreError(
    `stored document ${JSON.stringify(props.id)} in namespace ${JSON.stringify(props.ns)} is malformed${detail}`,
    { code: "invalid_stored_data", field },
  );
}

const SCHEME_RE = /^[A-Za-z][A-Za-z0-9+.-]*:\/\//;
const AT_SIGNS = ["@", "\uff20", "\ufe6b"] as const;
const URL_RE = /(?<![A-Za-z0-9+.-])[A-Za-z][A-Za-z0-9+.-]*:\/\/[^\s"'<>]+/g;
const PARAM_RE = /[?&#;]([^?&#;=\s'"]*)=/g;
const SECRET_NAME_RE = /(?:key|token|secret|password|passwd|pwd|signature|sig|auth|credential)s?$/;
const BEARER_RE = /\b(bearer|basic)\s+[A-Za-z0-9._~+/=-]+/gi;
const ENV_SECRET_RE =
  /\b(token|secret|password|passwd|pwd|api[_-]?key|authorization)\s*([=:])\s*(['"]?)(?!bearer\b|basic\b)[^\s,'";&}]+\3/gi;

export const UNENCODED_USERINFO =
  "the store URI has an unencoded character in its user or password; percent-encode it (/ as %2F, ? as %3F, # as %23, @ as %40, [ as %5B, ] as %5D)";

export function splitScheme(uri: string): [string, string] {
  const match = SCHEME_RE.exec(uri);
  return match ? [uri.slice(0, match[0].length - 3), uri.slice(match[0].length)] : ["", uri];
}

function uriAuthority(uri: string): [string, string] {
  const rest = splitScheme(uri)[1];
  const sep = rest.search(/[/?#]/);
  return [rest, sep === -1 ? rest : rest.slice(0, sep)];
}

function uriUserinfo(uri: string): [number, string] {
  const [rest, authority] = uriAuthority(uri);
  let end = -1;
  for (const at of AT_SIGNS) {
    const idx = authority.lastIndexOf(at);
    if (idx > end) end = idx;
  }
  return [uri.length - rest.length, authority.slice(0, Math.max(end, 0))];
}

function hasNfkcSeparator(authority: string): boolean {
  for (const ch of authority) {
    if (ch.charCodeAt(0) > 127 && /[/?#@:[\]]/.test(ch.normalize("NFKC"))) {
      return true;
    }
  }
  return false;
}

export function requireEncodedUserinfo(uri: string): void {
  const [rest, authority] = uriAuthority(uri);
  let lastAt = -1;
  for (const at of AT_SIGNS) {
    const idx = rest.lastIndexOf(at);
    if (idx > lastAt) lastAt = idx;
  }
  const userinfo = rest.slice(0, Math.max(lastAt, 0));
  const atCount = (authority.match(/@/g) ?? []).length;
  if (/[/?#[\]]/.test(userinfo) || atCount > 1 || hasNfkcSeparator(authority)) {
    throw new ValidationError(UNENCODED_USERINFO, { code: "invalid_setting", field: "uri" });
  }
}

function maskParams(text: string): string {
  const out: string[] = [];
  let kept = 0;
  PARAM_RE.lastIndex = 0;
  let match = PARAM_RE.exec(text);
  while (match !== null) {
    const scan = match.index + match[0].length;
    let decoded = match[1] ?? "";
    try {
      decoded = decodeURIComponent(decoded);
    } catch {
      // keep raw name if malformed escape
    }
    const name = decoded.toLowerCase().replace(/[^a-z0-9]/g, "");
    if (SECRET_NAME_RE.test(name)) {
      const rest = text.slice(scan);
      const valMatch = /^(?:[^&#\s"']|'(?=[^&#\s"]))+/.exec(rest);
      if (valMatch) {
        out.push(text.slice(kept, scan), "***");
        kept = scan + valMatch[0].length;
        PARAM_RE.lastIndex = kept;
      }
    }
    match = PARAM_RE.exec(text);
  }
  out.push(text.slice(kept));
  return out.join("");
}

export function maskUri(uri: string): string {
  const [start, userinfo] = uriUserinfo(uri);
  const hidden = userinfo ? `${uri.slice(0, start)}***${uri.slice(start + userinfo.length)}` : uri;
  return maskParams(hidden);
}

export function redactUri(text: string, uri?: string | null): string {
  if (!uri) return text;
  const masked = maskUri(uri);
  if (masked === uri) return text;
  let out = text;
  for (const render of [JSON.stringify, String]) {
    out = out.split(render(uri)).join(render(masked));
  }
  const [start, userinfo] = uriUserinfo(uri);
  if (userinfo) {
    const at = uri[start + userinfo.length];
    const escaped = JSON.stringify(userinfo).slice(1, -1);
    for (const form of [userinfo, escaped]) {
      out = out.split(`${form}${at}`).join(`***${at}`);
    }
  }
  return out;
}

export function redactUrls(text: string): string {
  return text.replace(URL_RE, (m) => maskUri(m));
}

export function redactUris(text: string, ...uris: Array<string | null | undefined>): string {
  let out = text;
  for (const uri of uris) {
    out = redactUri(out, uri);
  }
  return out;
}

export function redactSecret(text: string, ...secrets: Array<string | null | undefined>): string {
  let out = redactUrls(text);
  out = out.replace(BEARER_RE, (_, scheme: string) => `${scheme} ***`);
  out = out.replace(
    ENV_SECRET_RE,
    (_, k: string, sep: string, q: string) => `${k}${sep}${q}***${q}`,
  );
  for (const secret of secrets) {
    if (secret) {
      out = out.split(secret).join("***");
    }
  }
  return out;
}

export function escapeControls(text: string): string {
  let out = "";
  for (let i = 0; i < text.length; i += 1) {
    const code = text.charCodeAt(i);
    if (code === 0x0a) {
      out += "\\n";
    } else if (code === 0x0d) {
      out += "\\r";
    } else if (code === 0x09) {
      out += "\\t";
    } else if (
      code < 0x20 ||
      (code >= 0x7f && code <= 0x9f) ||
      (code >= 0xd800 && code <= 0xdfff) ||
      (code >= 0x200b && code <= 0x200f) ||
      (code >= 0x202a && code <= 0x202e) ||
      (code >= 0x2066 && code <= 0x2069) ||
      code === 0xfeff
    ) {
      out +=
        code < 0x100
          ? `\\x${code.toString(16).padStart(2, "0")}`
          : `\\u${code.toString(16).padStart(4, "0")}`;
    } else {
      out += text[i];
    }
  }
  return out;
}
