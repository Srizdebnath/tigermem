/**
 * Real JSON-RPC 2.0 MCP stdio server for TigerMem (TypeScript).
 *
 * - Read tools exposed by default; write tools gated behind includeWrite / --tools write.
 * - Built-in read-only guard on `run_cypher`.
 * - Structured ToolError payloads with once-per-session hint deduplication.
 */

import * as readline from "node:readline";
import { VERSION } from "./errors.js";
import { ERROR_HINTS, TOOL_BY_NAME, listTools, toMcpToolDict } from "./mcpSpec.js";
import type { ToolErrorPayload } from "./mcpSpec.js";
import { GraphSettings, openClient, redactSecrets } from "./runtime.js";

export const MCP_PROTOCOL_VERSION = "2024-11-05";
export const SERVER_NAME = "tigermem";
export const SERVER_VERSION = VERSION;

const CYPHER_STRIP_RE = /\/\/[^\n]*|\/\*[\s\S]*?\*\/|'(?:\\.|[^'\\])*'|"(?:\\.|[^"\\])*"/g;
const MUTATING_CYPHER_RE =
  /\b(CREATE|MERGE|DELETE|DETACH|SET|REMOVE|DROP|ALTER|TRUNCATE|LOAD\s+CSV|FOREACH)\b/i;

export class ReadOnlyQueryError extends Error {
  readonly code = "read_only_query";
  readonly field = "query";
  constructor(message: string) {
    super(message);
    this.name = "ReadOnlyQueryError";
  }
}

export function assertReadOnlyCypher(query: string): void {
  if (typeof query !== "string" || query.trim().length === 0) {
    throw new Error("query must be a non-empty string");
  }
  const stripped = query.replace(CYPHER_STRIP_RE, " ");
  const match = MUTATING_CYPHER_RE.exec(stripped);
  if (match) {
    throw new ReadOnlyQueryError(
      `Read-only query guard rejected mutating clause: ${(match[1] ?? "").toUpperCase()}`,
    );
  }
}

export class SessionHintTracker {
  private readonly seenCodes = new Set<string>();

  hintFor(code: string, explicitHint?: string | null): string | null {
    if (this.seenCodes.has(code)) return null;
    const hint = explicitHint != null ? explicitHint : (ERROR_HINTS[code] ?? null);
    if (hint) {
      this.seenCodes.add(code);
    }
    return hint ?? null;
  }

  reset(): void {
    this.seenCodes.clear();
  }
}

interface JsonRpcMessage {
  jsonrpc: string;
  id?: unknown;
  method?: unknown;
  params?: Record<string, unknown>;
}

function jsonrpcResult(id: unknown, result: Record<string, unknown>): Record<string, unknown> {
  return { jsonrpc: "2.0", id, result };
}

function jsonrpcError(
  id: unknown,
  code: number,
  message: string,
  data?: unknown,
): Record<string, unknown> {
  const error: Record<string, unknown> = { code, message };
  if (data !== undefined) error.data = data;
  return { jsonrpc: "2.0", id, error };
}

function classifyError(err: unknown): {
  message: string;
  errorType: string;
  code: string;
  field: string | null;
  retryable: boolean;
  hint: string | null;
} {
  if (err instanceof Error) {
    const record = err as unknown as Record<string, unknown>;
    const code = typeof record.code === "string" && record.code ? record.code : "internal_error";
    const field = typeof record.field === "string" ? record.field : null;
    const retryable = Boolean(record.retryable);
    const hint = typeof record.hint === "string" ? record.hint : null;
    return {
      message: err.message || err.name,
      errorType: err.name,
      code,
      field,
      retryable,
      hint,
    };
  }
  return {
    message: String(err),
    errorType: "Error",
    code: "internal_error",
    field: null,
    retryable: false,
    hint: null,
  };
}

type MCPMethod = (...args: unknown[]) => unknown;

interface MCPResourceClient {
  get: MCPMethod;
  list: MCPMethod;
  find: MCPMethod;
  create: MCPMethod;
  delete: MCPMethod;
  merge: MCPMethod;
  unmerge: MCPMethod;
}

export interface MCPClient {
  retrieve: MCPMethod;
  search: MCPMethod;
  neighbors: MCPMethod;
  diff: MCPMethod;
  checkAnswerable: MCPMethod;
  checkCitations: MCPMethod;
  runCypher: MCPMethod;
  entities: MCPResourceClient;
  relations: MCPResourceClient & { end: MCPMethod };
  preferences: Pick<MCPResourceClient, "get" | "list">;
  decisions: Pick<MCPResourceClient, "get" | "list">;
  sources: Pick<MCPResourceClient, "list">;
  insert: { text: MCPMethod; facts: MCPMethod };
  maintenance: { decay: MCPMethod; prune: MCPMethod; dedupe: MCPMethod };
}

export interface MCPServerOptions {
  settings?: GraphSettings;
  client?: MCPClient;
  clientFactory?: () => MCPClient | Promise<MCPClient>;
  includeWrite?: boolean;
}

export class MCPServer {
  readonly settings: GraphSettings;
  readonly includeWrite: boolean;
  private client: MCPClient | null;
  private readonly clientFactory: (() => MCPClient | Promise<MCPClient>) | undefined;
  private readonly hints = new SessionHintTracker();

  constructor(options: MCPServerOptions = {}) {
    this.settings = options.settings ?? new GraphSettings();
    this.includeWrite =
      options.includeWrite ??
      (this.settings.mcpTools === "write" || this.settings.mcpTools === "all");
    this.client = options.client ?? null;
    this.clientFactory = options.clientFactory;
  }

  private async getClient(): Promise<MCPClient> {
    if (this.client) return this.client;
    if (this.clientFactory) {
      this.client = await this.clientFactory();
      return this.client;
    }
    this.client = (await openClient(this.settings)) as unknown as MCPClient;
    return this.client;
  }

  private makeToolError(opts: {
    tool: string;
    message: string;
    errorType: string;
    code: string;
    field?: string | null;
    explicitHint?: string | null;
    retryable?: boolean;
  }): Record<string, unknown> {
    const safeMessage = redactSecrets(opts.message, this.settings);
    const payload: ToolErrorPayload = {
      error: safeMessage,
      error_type: opts.errorType,
      code: opts.code,
      field: opts.field ?? null,
      hint: this.hints.hintFor(opts.code, opts.explicitHint),
      retryable: opts.retryable ?? false,
      tool: opts.tool,
    };
    return {
      isError: true,
      content: [{ type: "text", text: JSON.stringify(payload) }],
      structuredContent: payload,
    };
  }

  private makeToolOk(data: unknown): Record<string, unknown> {
    const structured =
      data !== null && typeof data === "object" && !Array.isArray(data)
        ? data
        : { value: data ?? null };
    return {
      isError: false,
      content: [{ type: "text", text: JSON.stringify(data ?? null) }],
      structuredContent: structured,
    };
  }

  private async dispatchTool(name: string, args: Record<string, unknown>): Promise<unknown> {
    if (name === "run_cypher") {
      assertReadOnlyCypher(String(args.query ?? ""));
    }

    const client = await this.getClient();
    const handlers: Record<string, () => unknown> = {
      // Read tools
      retrieve: () => client.retrieve(args),
      search: () => client.search(args),
      neighbors: () => client.neighbors(args),
      graph_diff: () => client.diff(args),
      check_answerable: () => client.checkAnswerable(args),
      check_citations: () => client.checkCitations(args),
      get_entity: () => client.entities.get(args.id),
      list_entities: () => client.entities.list(args),
      find_entities: () => client.entities.find(args),
      get_relation: () => client.relations.get(args.id),
      list_relations: () => client.relations.list(args),
      get_preference: () => client.preferences.get(args.id),
      list_preferences: () => client.preferences.list(args),
      get_decision: () => client.decisions.get(args.id),
      list_decisions: () => client.decisions.list(args),
      list_sources: () => client.sources.list(args),
      run_cypher: () => client.runCypher(args),
      // Write tools
      insert_text: () => client.insert.text(args),
      insert_facts: () => client.insert.facts(args),
      create_entity: () => client.entities.create(args),
      delete_entity: () => client.entities.delete(args.id),
      merge_entities: () => client.entities.merge(args),
      unmerge_entities: () => client.entities.unmerge(args.merge_id),
      create_relation: () => client.relations.create(args),
      end_relation: () => client.relations.end(args),
      delete_relation: () => client.relations.delete(args.id),
      maintenance_decay: () => client.maintenance.decay(args),
      maintenance_prune: () => client.maintenance.prune(args),
      maintenance_dedupe: () => client.maintenance.dedupe(args),
    };

    const handler = handlers[name];
    if (!handler) {
      throw new Error(`Unknown tool handler: ${name}`);
    }
    return await handler();
  }

  async handleMessage(message: unknown): Promise<Record<string, unknown> | null> {
    if (!message || typeof message !== "object" || Array.isArray(message)) {
      return jsonrpcError(null, -32600, "Invalid Request: expected JSON-RPC 2.0 object");
    }
    const msg = message as JsonRpcMessage;
    if (msg.jsonrpc !== "2.0" || typeof msg.method !== "string") {
      return jsonrpcError(msg.id ?? null, -32600, "Invalid Request: bad jsonrpc or method");
    }
    const isNotification = !("id" in msg);
    const params = msg.params ?? {};
    if (typeof params !== "object" || Array.isArray(params)) {
      return jsonrpcError(msg.id ?? null, -32600, "Invalid Request: params must be an object");
    }

    if (msg.method === "notifications/initialized") {
      return null;
    }
    if (msg.method === "initialize") {
      this.hints.reset();
      return jsonrpcResult(msg.id, {
        protocolVersion: MCP_PROTOCOL_VERSION,
        capabilities: { tools: { listChanged: false } },
        serverInfo: { name: SERVER_NAME, version: SERVER_VERSION },
      });
    }
    if (msg.method === "ping") {
      return jsonrpcResult(msg.id, {});
    }
    if (msg.method === "tools/list") {
      return jsonrpcResult(msg.id, { tools: listTools(this.includeWrite).map(toMcpToolDict) });
    }
    if (msg.method === "tools/call") {
      const toolName = params.name;
      const toolArgs = (params.arguments ?? {}) as Record<string, unknown>;
      if (typeof toolName !== "string" || typeof toolArgs !== "object" || Array.isArray(toolArgs)) {
        return jsonrpcError(
          msg.id,
          -32602,
          "Invalid params: expected {name: string, arguments: object}",
        );
      }

      const spec = TOOL_BY_NAME.get(toolName);
      if (!spec) {
        return jsonrpcResult(
          msg.id,
          this.makeToolError({
            tool: toolName,
            message: `Unknown tool: ${toolName}`,
            errorType: "NotFoundError",
            code: "tool_not_found",
            field: "name",
          }),
        );
      }
      if (spec.access === "write" && !this.includeWrite) {
        return jsonrpcResult(
          msg.id,
          this.makeToolError({
            tool: toolName,
            message: `Tool '${toolName}' requires write mode (--tools write)`,
            errorType: "PermissionError",
            code: "write_disabled",
            field: "name",
          }),
        );
      }

      try {
        const result = await this.dispatchTool(toolName, toolArgs);
        return jsonrpcResult(msg.id, this.makeToolOk(result));
      } catch (err) {
        const info = classifyError(err);
        return jsonrpcResult(
          msg.id,
          this.makeToolError({
            tool: toolName,
            message: info.message,
            errorType: info.errorType,
            code: info.code,
            field: info.field,
            explicitHint: info.hint,
            retryable: info.retryable,
          }),
        );
      }
    }

    if (isNotification) return null;
    return jsonrpcError(msg.id, -32601, `Method not found: ${msg.method}`);
  }

  async handleLine(line: string): Promise<string | null> {
    const trimmed = line.trim();
    if (!trimmed) return null;
    let parsed: unknown;
    try {
      parsed = JSON.parse(trimmed);
    } catch (err) {
      const msg = err instanceof Error ? err.message : String(err);
      return JSON.stringify(jsonrpcError(null, -32700, `Parse error: ${msg}`));
    }
    const reply = await this.handleMessage(parsed);
    return reply === null ? null : JSON.stringify(reply);
  }

  async serveStreams(
    input: NodeJS.ReadableStream = process.stdin,
    output: NodeJS.WritableStream = process.stdout,
  ): Promise<void> {
    const rl = readline.createInterface({ input, crlfDelay: Number.POSITIVE_INFINITY });
    for await (const line of rl) {
      const reply = await this.handleLine(line);
      if (reply !== null) {
        output.write(`${reply}\n`);
      }
    }
  }
}

export async function runStdioServer(options: MCPServerOptions = {}): Promise<void> {
  const server = new MCPServer(options);
  await server.serveStreams();
}
