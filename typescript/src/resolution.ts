/**
 * Entity resolution ladder: exact, default, fuzzy, and LLM SameEntity judge.
 */

import { type LLMClient, mapLlmError } from "./extraction/llmExtractor.js";

export type ResolutionTier = "exact" | "default" | "fuzzy" | "llm";

export class ResolutionConflictError extends Error {
  code: string;
  field: string | null;
  hint: string | null;
  retryable: boolean;

  constructor(message: string, field: string | null = null) {
    super(message);
    this.name = "ResolutionConflictError";
    this.code = "external_id_conflict";
    this.field = field;
    this.hint = "Resolve the conflicting external_ids manually before merging.";
    this.retryable = false;
  }
}

export interface EntityCandidate {
  id: string;
  name: string;
  type: string;
  aliases?: string[];
  externalIds?: Record<string, string>;
}

export interface ResolutionMatch {
  candidateId: string;
  targetId: string;
  tier: ResolutionTier;
  score: number;
  reason: string;
}

export interface ResolutionResult {
  resolvedIdMap: Record<string, string>;
  matches: ResolutionMatch[];
  conflicts: string[];
  comparisons: number;
  llmCalls: number;
  tierUsed: ResolutionTier;
  truncated: boolean;
}

const ORG_TYPES = new Set([
  "organization",
  "org",
  "company",
  "corporation",
  "corp",
  "vendor",
  "institution",
]);
const ORG_SUFFIXES = new Set([
  "inc",
  "incorporated",
  "llc",
  "ltd",
  "limited",
  "corp",
  "corporation",
  "co",
  "gmbh",
  "plc",
  "sa",
  "sarl",
  "ag",
  "bv",
  "nv",
  "pty",
]);
const SYMBOL_SPELLING: Record<string, string> = {
  "c++": "c_plus_plus",
  "c#": "c_sharp",
  "f#": "f_sharp",
  ".net": "dot_net",
  "asp.net": "asp_dot_net",
};
const JSON_FENCE_RE = /```(?:json)?\s*([\s\S]*?)```/i;

export function canonicalName(name: string, entityType = "Entity"): string {
  const folded = name.normalize("NFKC").toLowerCase().trim().replace(/\s+/g, " ");
  const spelled = SYMBOL_SPELLING[folded];
  if (spelled !== undefined) return spelled;
  const tokens = folded
    .split(" ")
    .map((t) => t.replace(/^[.,;:!?"'()]+|[.,;:!?"'()]+$/g, ""))
    .filter(Boolean);
  if (ORG_TYPES.has(entityType.toLowerCase())) {
    while (tokens.length > 1) {
      const last = tokens[tokens.length - 1];
      if (last === undefined || !ORG_SUFFIXES.has(last)) break;
      tokens.pop();
    }
  }
  return tokens.join(" ");
}

export function checkExternalIdConflict(
  a: Record<string, string> = {},
  b: Record<string, string> = {},
): string | null {
  for (const [key, valA] of Object.entries(a)) {
    if (!valA) continue;
    const valB = b[key];
    if (!valB) continue;
    if (valA.trim() !== valB.trim()) return key;
  }
  return null;
}

export function levenshteinSimilarity(a: string, b: string): number {
  if (a === b) return 1.0;
  const la = a.length;
  const lb = b.length;
  if (la === 0 || lb === 0) return 0.0;
  let prev = Array.from({ length: lb + 1 }, (_, i) => i);
  for (let i = 1; i <= la; i++) {
    const curr = new Array<number>(lb + 1);
    curr[0] = i;
    const ca = a[i - 1];
    for (let j = 1; j <= lb; j++) {
      const cost = ca === b[j - 1] ? 0 : 1;
      curr[j] = Math.min((prev[j] ?? 0) + 1, (curr[j - 1] ?? 0) + 1, (prev[j - 1] ?? 0) + cost);
    }
    prev = curr;
  }
  return 1.0 - (prev[lb] ?? 0) / Math.max(la, lb);
}

function compatibleTypes(a: string, b: string): boolean {
  return a.toLowerCase() === b.toLowerCase() || a === "Entity" || b === "Entity";
}

function parseVerdict(raw: unknown): { same: boolean; confidence: number; reason: string } {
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
      return { same: false, confidence: 0, reason: "unparseable_llm_verdict" };
    }
  }
  if (!data) return { same: false, confidence: 0, reason: "invalid_llm_verdict" };
  const same = Boolean(data.same_entity);
  const rawConf = typeof data.confidence === "number" ? data.confidence : 0.5;
  return {
    same,
    confidence: Math.max(0, Math.min(1, rawConf)),
    reason:
      typeof data.reason === "string"
        ? data.reason
        : same
          ? "llm_same_entity"
          : "llm_different_entity",
  };
}

export async function resolveEntities(
  candidates: readonly EntityCandidate[],
  existing: readonly EntityCandidate[],
  options: {
    tier?: ResolutionTier;
    threshold?: number | undefined;
    maxComparisons?: number | undefined;
    llm?: LLMClient | undefined;
    llmFloor?: number;
    maxLlmCalls?: number;
    raiseOnConflict?: boolean;
  } = {},
): Promise<ResolutionResult> {
  const tier = options.tier ?? "default";
  const threshold = options.threshold ?? 0.85;
  const maxComparisons = options.maxComparisons ?? 500;
  const maxLlmCalls = options.maxLlmCalls ?? 20;
  const raiseOnConflict = options.raiseOnConflict ?? true;
  const llmFloor = options.llmFloor ?? Math.max(0.45, threshold - 0.3);

  const result: ResolutionResult = {
    resolvedIdMap: {},
    matches: [],
    conflicts: [],
    comparisons: 0,
    llmCalls: 0,
    tierUsed: tier,
    truncated: false,
  };

  if (candidates.length === 0 || existing.length === 0) {
    for (const c of candidates) result.resolvedIdMap[c.id] = c.id;
    return result;
  }

  const byExact = new Map<string, EntityCandidate[]>();
  const byCanon = new Map<string, EntityCandidate[]>();
  for (const ex of existing) {
    const names = [ex.name, ...(ex.aliases ?? [])].filter(Boolean);
    for (const n of names) {
      const trimmed = n.trim();
      const exArr = byExact.get(trimmed) ?? [];
      exArr.push(ex);
      byExact.set(trimmed, exArr);
      const cn = canonicalName(n, ex.type);
      if (cn) {
        const cnArr = byCanon.get(cn) ?? [];
        cnArr.push(ex);
        byCanon.set(cn, cnArr);
      }
    }
  }

  const guardConflict = (cand: EntityCandidate, target: EntityCandidate): boolean => {
    const key = checkExternalIdConflict(cand.externalIds, target.externalIds);
    if (!key) return false;
    const msg = `External ID conflict on key '${key}' between '${cand.id}' and '${target.id}'.`;
    result.conflicts.push(msg);
    if (raiseOnConflict) throw new ResolutionConflictError(msg, `external_ids.${key}`);
    return true;
  };

  for (const cand of candidates) {
    let matched: ResolutionMatch | null = null;
    const names = [cand.name, ...(cand.aliases ?? [])].filter(Boolean);

    for (const n of names) {
      for (const target of byExact.get(n.trim()) ?? []) {
        if (target.id === cand.id) {
          matched = {
            candidateId: cand.id,
            targetId: target.id,
            tier: "exact",
            score: 1,
            reason: "same_id",
          };
          break;
        }
        if (compatibleTypes(cand.type, target.type) && !guardConflict(cand, target)) {
          matched = {
            candidateId: cand.id,
            targetId: target.id,
            tier: "exact",
            score: 1,
            reason: "exact_name",
          };
          break;
        }
      }
      if (matched) break;
    }

    if (!matched && (tier === "default" || tier === "fuzzy" || tier === "llm")) {
      for (const n of names) {
        const cn = canonicalName(n, cand.type);
        for (const target of byCanon.get(cn) ?? []) {
          if (compatibleTypes(cand.type, target.type) && !guardConflict(cand, target)) {
            matched = {
              candidateId: cand.id,
              targetId: target.id,
              tier: "default",
              score: 0.98,
              reason: "canonical_name",
            };
            break;
          }
        }
        if (matched) break;
      }
    }

    const undecided: Array<{ score: number; target: EntityCandidate }> = [];
    if (!matched && (tier === "fuzzy" || tier === "llm")) {
      const candCanon = canonicalName(cand.name, cand.type);
      let bestScore = -1;
      let bestTarget: EntityCandidate | null = null;
      for (const target of existing) {
        if (result.comparisons >= maxComparisons) {
          result.truncated = true;
          break;
        }
        if (!compatibleTypes(cand.type, target.type)) continue;
        const targetCanon = canonicalName(target.name, target.type);
        result.comparisons += 1;
        const score = levenshteinSimilarity(candCanon, targetCanon);
        if (score >= threshold && score > bestScore) {
          bestScore = score;
          bestTarget = target;
        } else if (score >= llmFloor && score < threshold) {
          undecided.push({ score, target });
        }
      }
      if (bestTarget && !guardConflict(cand, bestTarget)) {
        matched = {
          candidateId: cand.id,
          targetId: bestTarget.id,
          tier: "fuzzy",
          score: bestScore,
          reason: "fuzzy_similarity",
        };
      }
    }

    if (!matched && tier === "llm" && options.llm && undecided.length > 0) {
      undecided.sort((a, b) => b.score - a.score);
      for (const { target } of undecided) {
        if (result.llmCalls >= maxLlmCalls) {
          result.truncated = true;
          break;
        }
        if (checkExternalIdConflict(cand.externalIds, target.externalIds) !== null) {
          guardConflict(cand, target);
          continue;
        }
        result.llmCalls += 1;
        const prompt = `Determine whether these two entity records refer to the same entity.\nEntity A: name=${cand.name}, type=${cand.type}\nEntity B: name=${target.name}, type=${target.type}\nReply as strict JSON: {"same_entity": boolean, "confidence": number, "reason": string}.`;
        let raw: unknown;
        try {
          raw = await options.llm.complete(prompt, {
            system: "You are an entity resolution judge.",
            temperature: 0,
          });
        } catch (err) {
          throw mapLlmError(err);
        }
        const verdict = parseVerdict(raw);
        if (verdict.same) {
          matched = {
            candidateId: cand.id,
            targetId: target.id,
            tier: "llm",
            score: verdict.confidence,
            reason: verdict.reason,
          };
          break;
        }
      }
    }

    if (matched) {
      result.resolvedIdMap[cand.id] = matched.targetId;
      result.matches.push(matched);
    } else {
      result.resolvedIdMap[cand.id] = cand.id;
    }
  }

  return result;
}
