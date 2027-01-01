/**
 * Structured LLM extraction tier with customizable prompts and coded error mapping.
 */

import {
  DEFAULT_PASSES,
  type ExtractionBundle,
  type ExtractionPass,
  extractDates,
} from "./regexExtractor.js";

const SECRET_RE =
  /(?:Bearer\s+[A-Za-z0-9\-._~+/]+=*|sk-[A-Za-z0-9_\-]{12,}|api[_-]?key["']?\s*[:=]\s*["']?[A-Za-z0-9_\-]{8,})/gi;
const JSON_FENCE_RE = /```(?:json)?\s*([\s\S]*?)```/i;

export function redactSecrets(message: string): string {
  return message.replace(SECRET_RE, "[REDACTED]");
}

export class LLMExtractionError extends Error {
  code: string;
  field: string | null;
  hint: string | null;
  retryable: boolean;

  constructor(
    message: string,
    options: {
      code?: string;
      field?: string | null;
      hint?: string | null;
      retryable?: boolean;
    } = {},
  ) {
    super(redactSecrets(message));
    this.name = "LLMExtractionError";
    this.code = options.code ?? "extraction_failed";
    this.field = options.field ?? null;
    this.hint = options.hint ?? null;
    this.retryable = options.retryable ?? false;
  }
}

export interface LLMCallOptions {
  system?: string;
  schema?: Record<string, unknown>;
  temperature?: number;
}

export interface LLMClient {
  complete(prompt: string, options?: LLMCallOptions): Promise<unknown>;
}

export interface PromptTemplate {
  system: string;
  user: string;
}

export const DEFAULT_PROMPTS: Record<ExtractionPass, PromptTemplate> = {
  entities: {
    system:
      'You are a precise knowledge-graph extractor. Extract entities as strict JSON: {"entities": [{"name": string, "type": string, "aliases": string[], "quote": string, "confidence": number}]}.',
    user: "{section}{schemaHint}{instructions}\nText:\n{text}",
  },
  relations: {
    system:
      'You are a precise knowledge-graph extractor. Extract directed relations as strict JSON: {"relations": [{"from_name": string, "type": string, "to_name": string, "from_type": string, "to_type": string, "event_time": string|null, "quote": string, "confidence": number}]}.',
    user: "{section}{schemaHint}{instructions}\nText:\n{text}",
  },
  preferences: {
    system:
      'You are a precise knowledge-graph extractor. Extract preferences as strict JSON: {"preferences": [{"subject_name": string, "stance": "prefer"|"avoid", "key": string, "value": string, "strength": number, "quote": string, "confidence": number}]}.',
    user: "{section}{schemaHint}{instructions}\nText:\n{text}",
  },
  decisions: {
    system:
      'You are a precise knowledge-graph extractor. Extract decisions as strict JSON: {"decisions": [{"actor_name": string|null, "title": string, "summary": string, "status": string, "outcome": string|null, "quote": string, "confidence": number}]}.',
    user: "{section}{schemaHint}{instructions}\nText:\n{text}",
  },
};

export function mapLlmError(err: unknown): LLMExtractionError {
  if (err instanceof LLMExtractionError) return err;
  const obj = (typeof err === "object" && err !== null ? err : {}) as Record<string, unknown>;
  const status =
    typeof obj.statusCode === "number"
      ? obj.statusCode
      : typeof obj.status === "number"
        ? obj.status
        : undefined;
  const rawMsg = redactSecrets(err instanceof Error ? err.message : String(err));
  const low = rawMsg.toLowerCase();

  if (status === 429 || low.includes("rate limit") || low.includes("too many requests")) {
    return new LLMExtractionError(rawMsg || "LLM rate limit exceeded.", {
      code: "llm_rate_limited",
      hint: "Back off and retry the request, or reduce concurrency.",
      retryable: true,
    });
  }
  if (
    status === 401 ||
    status === 403 ||
    low.includes("invalid api key") ||
    low.includes("unauthorized") ||
    low.includes("forbidden")
  ) {
    return new LLMExtractionError(rawMsg || "LLM authentication failed.", {
      code: "llm_auth_failed",
      hint: "Verify your LLM API key and permissions.",
      retryable: false,
    });
  }
  if (status === 404 || low.includes("model not found") || low.includes("does not exist")) {
    return new LLMExtractionError(rawMsg || "Requested LLM model was not found.", {
      code: "llm_model_not_found",
      field: "model",
      hint: "Check the configured LLM model identifier.",
      retryable: false,
    });
  }
  return new LLMExtractionError(rawMsg || "LLM extraction failed.", {
    code: "extraction_failed",
    hint: "Inspect provider status and retry if transient.",
    retryable: false,
  });
}

function parseJsonPayload(raw: unknown, passName: string): Record<string, unknown> {
  if (typeof raw === "object" && raw !== null && !Array.isArray(raw)) {
    return raw as Record<string, unknown>;
  }
  if (typeof raw === "string") {
    let stripped = raw.trim();
    const fence = JSON_FENCE_RE.exec(stripped);
    if (fence) stripped = (fence[1] ?? "").trim();
    try {
      const parsed: unknown = JSON.parse(stripped);
      if (typeof parsed !== "object" || parsed === null || Array.isArray(parsed)) {
        throw new LLMExtractionError(`Expected JSON object for '${passName}' pass.`, {
          code: "invalid_llm_output",
          field: passName,
          retryable: true,
        });
      }
      return parsed as Record<string, unknown>;
    } catch (e) {
      if (e instanceof LLMExtractionError) throw e;
      throw new LLMExtractionError(`Malformed JSON returned for '${passName}' pass.`, {
        code: "invalid_llm_output",
        field: passName,
        retryable: true,
      });
    }
  }
  throw new LLMExtractionError(`Unsupported LLM output type for '${passName}' pass.`, {
    code: "invalid_llm_output",
    field: passName,
    retryable: true,
  });
}

function locateQuote(text: string, quote: string, baseOffset: number): [number, number] {
  if (!quote) return [baseOffset, baseOffset];
  const idx = text.indexOf(quote);
  if (idx >= 0) return [baseOffset + idx, baseOffset + idx + quote.length];
  return [baseOffset, baseOffset];
}

function clampConf(val: unknown, fallback: number): number {
  const num = typeof val === "number" ? val : Number(val);
  if (!Number.isFinite(num)) return fallback;
  return Math.max(0, Math.min(1, num));
}

export async function extractWithLlm(
  text: string,
  client: LLMClient,
  options: {
    baseOffset?: number;
    section?: string | null;
    instructions?: string | undefined;
    prompts?: Partial<Record<ExtractionPass, PromptTemplate>> | undefined;
    schemaHint?: string;
    passes?: readonly ExtractionPass[];
    temperature?: number;
  } = {},
): Promise<{ bundle: ExtractionBundle; llmCalls: number }> {
  const baseOffset = options.baseOffset ?? 0;
  const passes = options.passes ?? DEFAULT_PASSES;
  const prompts: Record<ExtractionPass, PromptTemplate> = {
    ...DEFAULT_PROMPTS,
    ...options.prompts,
  };
  const bundle: ExtractionBundle = {
    entities: [],
    relations: [],
    preferences: [],
    decisions: [],
    dates: extractDates(text, baseOffset),
    tier: "llm",
  };

  const instBlock = options.instructions?.trim()
    ? `\nAdditional instructions:\n${options.instructions.trim()}\n`
    : "";
  const secBlock = options.section ? `\nSection: ${options.section}\n` : "";
  const schemaBlock = options.schemaHint?.trim()
    ? `\nSchema guidance:\n${options.schemaHint.trim()}\n`
    : "";

  let llmCalls = 0;
  for (const passName of passes) {
    const tpl = prompts[passName];
    const prompt = tpl.user
      .replace("{section}", secBlock)
      .replace("{schemaHint}", schemaBlock)
      .replace("{instructions}", instBlock)
      .replace("{text}", text);
    llmCalls += 1;

    let raw: unknown;
    try {
      raw = await client.complete(prompt, {
        system: tpl.system,
        schema: {
          type: "object",
          properties: { [passName]: { type: "array" } },
          required: [passName],
        },
        temperature: options.temperature ?? 0,
      });
    } catch (err) {
      throw mapLlmError(err);
    }

    const payload = parseJsonPayload(raw, passName);
    const items = payload[passName];
    if (!Array.isArray(items)) {
      throw new LLMExtractionError(`Missing or non-array field '${passName}' in LLM output.`, {
        code: "invalid_llm_output",
        field: passName,
        retryable: true,
      });
    }

    for (const rawItem of items) {
      if (typeof rawItem !== "object" || rawItem === null) {
        throw new LLMExtractionError(`Invalid item in '${passName}' pass.`, {
          code: "invalid_llm_output",
          field: passName,
          retryable: true,
        });
      }
      const item = rawItem as Record<string, unknown>;
      const quote = typeof item.quote === "string" ? item.quote : "";
      const [startOffset, endOffset] = locateQuote(text, quote, baseOffset);

      if (passName === "entities") {
        if (typeof item.name !== "string" || !item.name.trim()) {
          throw new LLMExtractionError("Entity item must include a non-empty 'name'.", {
            code: "invalid_llm_output",
            field: "entities",
            retryable: true,
          });
        }
        bundle.entities.push({
          name: item.name.trim(),
          type: typeof item.type === "string" && item.type.trim() ? item.type.trim() : "Entity",
          aliases: Array.isArray(item.aliases)
            ? item.aliases.filter((a): a is string => typeof a === "string")
            : [],
          properties:
            typeof item.properties === "object" && item.properties !== null
              ? (item.properties as Record<string, unknown>)
              : {},
          quote,
          startOffset,
          endOffset,
          confidence: clampConf(item.confidence, 0.85),
        });
      } else if (passName === "relations") {
        if (
          typeof item.from_name !== "string" ||
          typeof item.type !== "string" ||
          typeof item.to_name !== "string"
        ) {
          throw new LLMExtractionError(
            "Relation item must include 'from_name', 'type', and 'to_name'.",
            {
              code: "invalid_llm_output",
              field: "relations",
              retryable: true,
            },
          );
        }
        bundle.relations.push({
          fromName: item.from_name.trim(),
          type: item.type.trim().toUpperCase().replace(/\s+/g, "_"),
          toName: item.to_name.trim(),
          fromType: typeof item.from_type === "string" ? item.from_type.trim() : "Entity",
          toType: typeof item.to_type === "string" ? item.to_type.trim() : "Entity",
          properties:
            typeof item.properties === "object" && item.properties !== null
              ? (item.properties as Record<string, unknown>)
              : {},
          eventTime: typeof item.event_time === "string" ? item.event_time : null,
          quote,
          startOffset,
          endOffset,
          confidence: clampConf(item.confidence, 0.85),
        });
      } else if (passName === "preferences") {
        if (typeof item.subject_name !== "string" || typeof item.value !== "string") {
          throw new LLMExtractionError("Preference item must include 'subject_name' and 'value'.", {
            code: "invalid_llm_output",
            field: "preferences",
            retryable: true,
          });
        }
        bundle.preferences.push({
          subjectName: item.subject_name.trim(),
          stance: typeof item.stance === "string" ? item.stance.trim().toLowerCase() : "prefer",
          key: typeof item.key === "string" ? item.key.trim() : "preference",
          value: item.value.trim(),
          strength: clampConf(item.strength, 0.8),
          quote,
          startOffset,
          endOffset,
          confidence: clampConf(item.confidence, 0.85),
        });
      } else if (passName === "decisions") {
        if (typeof item.title !== "string" || !item.title.trim()) {
          throw new LLMExtractionError("Decision item must include a non-empty 'title'.", {
            code: "invalid_llm_output",
            field: "decisions",
            retryable: true,
          });
        }
        bundle.decisions.push({
          actorName: typeof item.actor_name === "string" ? item.actor_name.trim() : null,
          title: item.title.trim(),
          summary: typeof item.summary === "string" ? item.summary.trim() : item.title.trim(),
          status: typeof item.status === "string" ? item.status.trim() : "accepted",
          outcome: typeof item.outcome === "string" ? item.outcome.trim() : null,
          quote,
          startOffset,
          endOffset,
          confidence: clampConf(item.confidence, 0.85),
        });
      }
    }
  }

  return { bundle, llmCalls };
}
