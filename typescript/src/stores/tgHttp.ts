// Real HTTPS client for TigerGraph Savanna Cloud (RESTPP, GSQL, openCypher).

import { StoreError, TransientError, ValidationError } from "./docRows.js";

const PAUSED_MARKERS = [
  "paused",
  "stopped",
  "not started",
  "workgroup is stopped",
  "workspace is paused",
  "warming up",
  "starting",
  "cold start",
  "no active",
];

export function redactSecrets(text: string, extraSecrets: string[] = []): string {
  let out = text
    .replace(/(Bearer\s+)[A-Za-z0-9\-._~+/=]+/gi, "$1[REDACTED]")
    .replace(
      /((?:token|secret|password|apikey|api_key)\s*[=:]\s*)['"]?[A-Za-z0-9\-._~+/=]+['"]?/gi,
      "$1[REDACTED]",
    );
  for (const s of extraSecrets) {
    if (s && s.length >= 4) {
      out = out.split(s).join("[REDACTED]");
    }
  }
  return out;
}

export function normalizeBaseUrl(host: string, port?: number | null, allowHttp = false): string {
  let raw = (host ?? "").trim();
  if (!raw) {
    throw new ValidationError("TigerGraph host must be a non-empty URL or hostname.", {
      code: "invalid_input",
      field: "host",
    });
  }
  if (!raw.includes("://")) {
    const scheme =
      allowHttp && (raw.startsWith("127.0.0.1") || raw.startsWith("localhost")) ? "http" : "https";
    raw = `${scheme}://${raw}`;
  }
  const parsed = new URL(raw);
  if (parsed.protocol !== "https:" && parsed.protocol !== "http:") {
    throw new ValidationError(`Unsupported URL scheme '${parsed.protocol}'; use https://.`, {
      code: "invalid_input",
      field: "host",
    });
  }
  if (parsed.protocol === "http:" && !allowHttp) {
    throw new ValidationError(
      "Plain HTTP is disallowed for TigerGraph Savanna Cloud; use https://.",
      {
        code: "invalid_input",
        field: "host",
      },
    );
  }
  if (parsed.username || parsed.password) {
    throw new ValidationError(
      "Do not embed credentials in host URL; pass token or secret separately.",
      {
        code: "invalid_input",
        field: "host",
      },
    );
  }
  const defaultPort = parsed.protocol === "https:" ? "443" : "80";
  const effectivePort = port != null ? String(port) : parsed.port;
  const hostPart =
    effectivePort && effectivePort !== defaultPort
      ? `${parsed.hostname}:${effectivePort}`
      : parsed.hostname;
  const pathPart = parsed.pathname.replace(/\/+$/, "");
  return `${parsed.protocol}//${hostPart}${pathPart}`;
}

export interface TigerGraphHTTPConfig {
  host: string;
  graph?: string;
  token?: string | null;
  secret?: string | null;
  port?: number | null;
  timeoutMs?: number;
  maxRetries?: number;
  retryBackoffBaseMs?: number;
  retryBackoffCapMs?: number;
  allowHttp?: boolean;
}

export class TigerGraphHTTPClient {
  readonly baseUrl: string;
  readonly graph: string;
  private readonly config: Required<
    Pick<
      TigerGraphHTTPConfig,
      "timeoutMs" | "maxRetries" | "retryBackoffBaseMs" | "retryBackoffCapMs" | "allowHttp"
    >
  > &
    TigerGraphHTTPConfig;
  private token: string | null;

  constructor(config: TigerGraphHTTPConfig) {
    this.config = {
      timeoutMs: 30_000,
      maxRetries: 3,
      retryBackoffBaseMs: 250,
      retryBackoffCapMs: 4_000,
      allowHttp: false,
      ...config,
    };
    this.graph = config.graph ?? "tigermem";
    this.token = config.token ?? null;
    this.baseUrl = normalizeBaseUrl(config.host, config.port, this.config.allowHttp);
  }

  private secrets(): string[] {
    const list: string[] = [];
    if (this.config.token) list.push(this.config.token);
    if (this.config.secret) list.push(this.config.secret);
    if (this.token) list.push(this.token);
    return list;
  }

  redact(text: string): string {
    return redactSecrets(text, this.secrets());
  }

  async ensureToken(): Promise<string | null> {
    if (this.token) {
      return this.token;
    }
    if (!this.config.secret) {
      return null;
    }
    const payload = { secret: this.config.secret, graph: this.graph };
    let data: Record<string, unknown>;
    try {
      data = await this.requestJson("POST", "/gsql/v1/tokens", { body: payload, auth: false });
    } catch (err) {
      if (err instanceof StoreError && err.code === "database_not_found") {
        data = await this.requestJson("POST", "/restpp/requesttoken", {
          body: payload,
          auth: false,
        });
      } else {
        throw err;
      }
    }
    let tok = typeof data.token === "string" ? data.token : null;
    if (!tok && data.results && typeof data.results === "object" && !Array.isArray(data.results)) {
      const nested = (data.results as Record<string, unknown>).token;
      if (typeof nested === "string") tok = nested;
    }
    if (!tok) {
      throw new StoreError("TigerGraph token exchange succeeded without returning a token.", {
        code: "store_auth_failed",
        hint: "Verify TIGERMEM_TG_SECRET is valid for the configured graph.",
      });
    }
    this.token = tok;
    return tok;
  }

  private classifyHttpError(status: number, bodyText: string, path: string): StoreError {
    const safe = this.redact(bodyText.slice(0, 400));
    const lower = safe.toLowerCase();

    if (status === 401 || status === 403) {
      return new StoreError(
        `TigerGraph authentication failed (HTTP ${status}) on ${path}: ${safe}`,
        {
          code: "store_auth_failed",
          hint: "Check TIGERMEM_TG_TOKEN or TIGERMEM_TG_SECRET permissions for this graph.",
        },
      );
    }
    if (
      (status === 502 || status === 503 || status === 504) &&
      PAUSED_MARKERS.some((m) => lower.includes(m))
    ) {
      return new StoreError(`TigerGraph Savanna workgroup is not ready (HTTP ${status}): ${safe}`, {
        code: "store_not_started",
        hint: "Resume the Savanna Cloud workgroup/workspace and retry once active.",
        retryable: true,
      });
    }
    if (status === 404) {
      return new StoreError(
        `TigerGraph endpoint or graph not found (HTTP 404) on ${path}: ${safe}`,
        {
          code: "database_not_found",
          hint: "Verify TIGERMEM_TG_HOST and TIGERMEM_TG_GRAPH match an existing graph.",
        },
      );
    }
    if (status === 429 || status === 502 || status === 503 || status === 504) {
      return new TransientError(
        `TigerGraph temporarily unavailable (HTTP ${status}) on ${path}: ${safe}`,
        {
          code: "transient_error",
          retryable: true,
        },
      );
    }
    if (status === 408 || lower.includes("rest-4000") || lower.includes("timeout")) {
      return new TransientError(`TigerGraph query timed out (HTTP ${status}) on ${path}: ${safe}`, {
        code: "query_failed",
        retryable: true,
      });
    }
    if (status >= 500) {
      return new TransientError(`TigerGraph server error (HTTP ${status}) on ${path}: ${safe}`, {
        code: "store_error",
        retryable: true,
      });
    }
    if (PAUSED_MARKERS.some((m) => lower.includes(m))) {
      return new StoreError(`TigerGraph Savanna workgroup is not ready (HTTP ${status}): ${safe}`, {
        code: "store_not_started",
        retryable: true,
      });
    }
    return new StoreError(`TigerGraph request failed (HTTP ${status}) on ${path}: ${safe}`, {
      code: "query_failed",
    });
  }

  private async requestJson(
    method: string,
    path: string,
    opts: {
      params?: Record<string, string | number | boolean | null | undefined>;
      body?: unknown;
      auth?: boolean;
      allowRetry?: boolean;
      timeoutMs?: number | undefined;
    } = {},
  ): Promise<Record<string, unknown>> {
    const auth = opts.auth ?? true;
    const allowRetry = opts.allowRetry ?? true;
    const timeoutMs = opts.timeoutMs ?? this.config.timeoutMs;
    const attempts = allowRetry ? this.config.maxRetries + 1 : 1;

    const url = new URL(`${this.baseUrl}${path}`);
    if (opts.params) {
      for (const [k, v] of Object.entries(opts.params)) {
        if (v !== null && v !== undefined) {
          url.searchParams.set(k, String(v));
        }
      }
    }

    const headers: Record<string, string> = { Accept: "application/json" };
    let bodyStr: string | undefined;
    if (opts.body !== undefined) {
      headers["Content-Type"] = "application/json";
      bodyStr = JSON.stringify(opts.body);
    }
    if (auth) {
      const tok = await this.ensureToken();
      if (tok) {
        headers.Authorization = `Bearer ${tok}`;
      }
    }

    let lastErr: StoreError | null = null;
    for (let attempt = 0; attempt < attempts; attempt += 1) {
      const controller = new AbortController();
      const timer = setTimeout(() => controller.abort(), timeoutMs);
      try {
        const res = await fetch(url, {
          method,
          headers,
          ...(bodyStr !== undefined ? { body: bodyStr } : {}),
          signal: controller.signal,
        });
        const text = await res.text();
        if (!res.ok) {
          const err = this.classifyHttpError(res.status, text, path);
          lastErr = err;
          if (err.retryable && attempt + 1 < attempts) {
            await this.sleepBackoff(attempt);
            continue;
          }
          throw err;
        }
        if (!text.trim()) {
          return {};
        }
        const parsed = JSON.parse(text) as unknown;
        if (parsed === null || typeof parsed !== "object" || Array.isArray(parsed)) {
          return { results: parsed };
        }
        const obj = parsed as Record<string, unknown>;
        if (obj.error === true) {
          const msg = this.redact(String(obj.message ?? "Unknown TigerGraph error"));
          const lower = msg.toLowerCase();
          if (lower.includes("rest-4000") || lower.includes("timeout")) {
            throw new TransientError(msg, { code: "query_failed", retryable: true });
          }
          if (PAUSED_MARKERS.some((m) => lower.includes(m))) {
            throw new StoreError(msg, { code: "store_not_started", retryable: true });
          }
          throw new StoreError(msg, { code: "query_failed" });
        }
        return obj;
      } catch (err) {
        if (err instanceof StoreError) {
          throw err;
        }
        const isAbort = (err as Error).name === "AbortError";
        const mapped = isAbort
          ? new TransientError(`TigerGraph request timed out after ${timeoutMs}ms on ${path}.`, {
              code: "query_failed",
              retryable: true,
            })
          : new TransientError(
              `TigerGraph connection error on ${path}: ${this.redact((err as Error).message)}`,
              { code: "transient_error", retryable: true },
            );
        lastErr = mapped;
        if (attempt + 1 < attempts) {
          await this.sleepBackoff(attempt);
          continue;
        }
        throw mapped;
      } finally {
        clearTimeout(timer);
      }
    }
    throw lastErr ?? new TransientError(`TigerGraph request failed on ${path}.`);
  }

  private async sleepBackoff(attempt: number): Promise<void> {
    const base = Math.min(
      this.config.retryBackoffBaseMs * 2 ** attempt,
      this.config.retryBackoffCapMs,
    );
    const delay = base + Math.random() * base * 0.25;
    await new Promise((resolve) => setTimeout(resolve, delay));
  }

  restppEcho(): Promise<Record<string, unknown>> {
    return this.requestJson("GET", "/restpp/echo");
  }

  upsertGraph(
    payload: Record<string, unknown>,
    atomic = true,
    ack = "all",
  ): Promise<Record<string, unknown>> {
    const params: Record<string, string> = { ack };
    if (atomic) params.atomic = "true";
    return this.requestJson("POST", `/restpp/graph/${encodeURIComponent(this.graph)}`, {
      params,
      body: payload,
    });
  }

  /** Direct RESTPP vertex read by primary key (avoids full-scan GSQL). */
  async getVertex(
    vertexType: string,
    vertexId: string,
    timeoutMs?: number,
  ): Promise<Record<string, unknown> | null> {
    const g = encodeURIComponent(this.graph);
    let resp: Record<string, unknown>;
    try {
      resp = await this.requestJson(
        "GET",
        `/restpp/graph/${g}/vertices/${encodeURIComponent(vertexType)}/${encodeURIComponent(vertexId)}`,
        { timeoutMs },
      );
    } catch (err) {
      if (err instanceof StoreError) {
        const msg = err.message.toLowerCase();
        if (
          err.code === "database_not_found" ||
          msg.includes("rest-3002") ||
          msg.includes("does not exist") ||
          msg.includes("not a valid vertex id") ||
          msg.includes("invalid vertex id")
        ) {
          return null;
        }
      }
      throw err;
    }
    const results = resp.results;
    if (
      Array.isArray(results) &&
      results.length > 0 &&
      typeof results[0] === "object" &&
      results[0] !== null
    ) {
      return results[0] as Record<string, unknown>;
    }
    return null;
  }

  /** Direct RESTPP edge read from a vertex (avoids full-scan GSQL). */
  async getEdgesFrom(
    vertexType: string,
    vertexId: string,
    edgeType = "TMEdge",
    timeoutMs?: number,
  ): Promise<Array<Record<string, unknown>>> {
    const g = encodeURIComponent(this.graph);
    let resp: Record<string, unknown>;
    try {
      resp = await this.requestJson(
        "GET",
        `/restpp/graph/${g}/edges/${encodeURIComponent(vertexType)}/${encodeURIComponent(vertexId)}/${encodeURIComponent(edgeType)}`,
        { timeoutMs },
      );
    } catch (err) {
      if (err instanceof StoreError) {
        const msg = err.message.toLowerCase();
        if (
          err.code === "database_not_found" ||
          msg.includes("rest-3002") ||
          msg.includes("does not exist") ||
          msg.includes("not a valid vertex id") ||
          msg.includes("invalid vertex id") ||
          msg.includes("not a valid edge id") ||
          msg.includes("invalid edge id")
        ) {
          return [];
        }
      }
      throw err;
    }
    const results = resp.results;
    return Array.isArray(results)
      ? (results.filter(
          (r): r is Record<string, unknown> => typeof r === "object" && r !== null,
        ) as Array<Record<string, unknown>>)
      : [];
  }

  runQuery(
    queryName: string,
    params: Record<string, unknown> = {},
    timeoutMs?: number,
  ): Promise<Record<string, unknown>> {
    return this.requestJson(
      "POST",
      `/restpp/query/${encodeURIComponent(this.graph)}/${encodeURIComponent(queryName)}`,
      { body: params, timeoutMs },
    );
  }

  runCypher(
    cypher: string,
    params?: Record<string, unknown>,
    timeoutMs?: number,
  ): Promise<Record<string, unknown>> {
    const body: Record<string, unknown> = { query: cypher };
    if (params) body.parameters = params;
    return this.requestJson("POST", `/restpp/cypher/${encodeURIComponent(this.graph)}`, {
      body,
      timeoutMs,
    });
  }
}
