/**
 * Contradiction handling ladder: off, warn, supersede, and bounded LLM judge.
 */

import { type LLMClient, mapLlmError } from "./extraction/llmExtractor.js";

export type ContradictionMode = "off" | "warn" | "supersede" | "llm";

export class RelationCertifiedError extends Error {
  code: string;
  field: string | null;
  hint: string | null;
  retryable: boolean;

  constructor(message: string, field: string | null = null) {
    super(message);
    this.name = "RelationCertifiedError";
    this.code = "relation_certified";
    this.field = field;
    this.hint = "Uncertify or explicitly update/correct the relation before replacing it.";
    this.retryable = false;
  }
}

export interface InsertWarning {
  code: string;
  message: string;
  field?: string;
  hint?: string;
}

export interface RelationRecord {
  id: string;
  fromId: string;
  type: string;
  toId: string;
  eventTime?: string | null;
  validTo?: string | null;
  isCurrent: boolean;
  certified?: unknown;
  invalidatedBy?: string | null;
  properties?: Record<string, unknown>;
}

export interface ContradictionResult {
  action: "none" | "duplicate" | "warn" | "supersede" | "coexist" | "blocked_certified";
  warnings: InsertWarning[];
  supersededIds: string[];
  blockedCertifiedIds: string[];
  llmCalls: number;
  tierUsed: ContradictionMode;
}

const JSON_FENCE_RE = /```(?:json)?\s*([\s\S]*?)```/i;

function parseJudgeVerdict(raw: unknown): { verdict: string; reason: string } {
  let data: Record<string, unknown> | null = null;
  if (typeof raw === "object" && raw !== null && !Array.isArray(raw)) {
    data = raw as Record<string, unknown>;
  } else if (typeof raw === "string") {
    let text = raw.trim();
    const fence = JSON_FENCE_RE.exec(text);
    if (fence) text = (fence[1] ?? "").trim();
    try {
      const parsed: unknown = JSON.parse(text);
      if (typeof parsed === "object" && parsed !== null && !Array.isArray(parsed)) {
        data = parsed as Record<string, unknown>;
      }
    } catch {
      return { verdict: "coexist", reason: "unparseable_judge_verdict" };
    }
  }
  if (!data) return { verdict: "coexist", reason: "invalid_judge_verdict" };
  let verdict = typeof data.verdict === "string" ? data.verdict.trim().toLowerCase() : "coexist";
  if (!["supersede", "contradicts", "coexist", "duplicate"].includes(verdict)) {
    verdict = "coexist";
  }
  return { verdict, reason: typeof data.reason === "string" ? data.reason : verdict };
}

export function findRivals(
  newRel: RelationRecord,
  existing: readonly RelationRecord[],
  singleValueTypes?: readonly string[],
): { isDuplicate: boolean; rivals: RelationRecord[] } {
  const normType = newRel.type.trim().toUpperCase();
  const enforceSingle =
    singleValueTypes === undefined ||
    singleValueTypes.some((t) => t.trim().toUpperCase() === normType);
  const rivals: RelationRecord[] = [];
  for (const ex of existing) {
    if (!ex.isCurrent) continue;
    if (ex.fromId !== newRel.fromId) continue;
    if (ex.type.trim().toUpperCase() !== normType) continue;
    if (ex.toId === newRel.toId) return { isDuplicate: true, rivals: [] };
    if (enforceSingle) rivals.push(ex);
  }
  return { isDuplicate: false, rivals };
}

export async function handleContradiction(
  newRel: RelationRecord,
  existing: readonly RelationRecord[],
  options: {
    mode?: ContradictionMode;
    singleValueTypes?: readonly string[] | undefined;
    llm?: LLMClient | undefined;
    raiseOnCertified?: boolean;
  } = {},
): Promise<ContradictionResult> {
  const mode = options.mode ?? "warn";
  const raiseOnCertified = options.raiseOnCertified ?? true;
  const result: ContradictionResult = {
    action: "none",
    warnings: [],
    supersededIds: [],
    blockedCertifiedIds: [],
    llmCalls: 0,
    tierUsed: mode,
  };

  if (mode === "off") return result;

  const { isDuplicate, rivals } = findRivals(newRel, existing, options.singleValueTypes);
  if (isDuplicate) {
    result.action = "duplicate";
    return result;
  }
  if (rivals.length === 0) return result;

  if (mode === "warn") {
    result.action = "warn";
    for (const rival of rivals) {
      result.warnings.push({
        code: "contradiction_detected",
        field: rival.id,
        message: `New relation (${newRel.fromId}, ${newRel.type}, ${newRel.toId}) rivals existing (${rival.fromId}, ${rival.type}, ${rival.toId}).`,
        hint: "Use contradiction='supersede' or explicitly end/update the old relation.",
      });
    }
    return result;
  }

  let shouldSupersede = mode === "supersede";
  if (mode === "llm") {
    if (!options.llm) {
      result.action = "warn";
      result.warnings.push({
        code: "llm_unavailable",
        field: "contradiction",
        message: "LLM judge requested without an LLMClient; falling back to warn.",
      });
      return result;
    }
    // Strictly bounded: AT MOST 1 LLM call per new rival relation.
    result.llmCalls = 1;
    const summary = rivals
      .map(
        (r) =>
          `- id=${r.id}: (${r.fromId}) -[${r.type}]-> (${r.toId}) eventTime=${r.eventTime ?? "null"}`,
      )
      .join("\n");
    const prompt = `Judge whether the new relation supersedes the existing rival(s) or can coexist.\nNew: (${newRel.fromId}) -[${newRel.type}]-> (${newRel.toId}) eventTime=${newRel.eventTime ?? "null"}\nExisting:\n${summary}\nReply as strict JSON: {"verdict": "supersede"|"contradicts"|"coexist"|"duplicate", "reason": string}.`;
    let raw: unknown;
    try {
      raw = await options.llm.complete(prompt, {
        system: "You are a temporal knowledge-graph contradiction judge.",
        temperature: 0,
      });
    } catch (err) {
      throw mapLlmError(err);
    }
    const { verdict, reason } = parseJudgeVerdict(raw);
    if (verdict === "duplicate") {
      result.action = "duplicate";
      return result;
    }
    if (verdict === "coexist") {
      result.action = "coexist";
      return result;
    }
    shouldSupersede = true;
    result.warnings.push({
      code: "contradiction_judged",
      field: newRel.id,
      message: `LLM judge verdict '${verdict}': ${reason}`,
    });
  }

  if (shouldSupersede) {
    for (const rival of rivals) {
      if (rival.certified) {
        result.blockedCertifiedIds.push(rival.id);
        const msg = `Cannot supersede certified relation '${rival.id}'.`;
        if (raiseOnCertified) throw new RelationCertifiedError(msg, rival.id);
        result.warnings.push({ code: "relation_certified", field: rival.id, message: msg });
        continue;
      }
      rival.isCurrent = false;
      rival.validTo = newRel.eventTime ?? null;
      rival.invalidatedBy = newRel.id;
      result.supersededIds.push(rival.id);
    }
    result.action =
      result.blockedCertifiedIds.length > 0 && result.supersededIds.length === 0
        ? "blocked_certified"
        : "supersede";
  }

  return result;
}
