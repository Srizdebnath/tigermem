/**
 * Answerability and citation verification checks for grounded agent responses.
 * Parity target: src/tigermem/citations.py
 */

import {
  buildAdjacency,
  extractNodeId,
  extractSynonyms,
  loadGraphFromStore,
  round6,
  tokenize,
} from "./retrieval.js";
import type { GraphEdge, GraphNode, GraphStoreLike, SchemaLike } from "./retrieval.js";

const STOPWORDS = new Set([
  "a",
  "an",
  "and",
  "are",
  "as",
  "at",
  "be",
  "by",
  "did",
  "do",
  "does",
  "for",
  "from",
  "has",
  "have",
  "how",
  "in",
  "is",
  "it",
  "of",
  "on",
  "or",
  "that",
  "the",
  "to",
  "was",
  "were",
  "what",
  "when",
  "where",
  "which",
  "who",
  "why",
  "with",
]);

const CITATION_BRACKET_RE = /\[([0-9]+(?:\s*,\s*[0-9]+)*)\]/g;

function cmpStr(a: string, b: string): number {
  return a < b ? -1 : a > b ? 1 : 0;
}

export interface AnswerabilityReport {
  question: string;
  answerable: boolean;
  coverage: number;
  matched_terms: string[];
  missing_terms: string[];
  entity_ids: string[];
  connected: boolean;
  components: string[][];
  reasons: string[];
}

export interface CitationIssue {
  code: string;
  index: number | null;
  message: string;
}

export interface CitationReport {
  valid: boolean;
  cited_indices: number[];
  valid_indices: number[];
  invalid_indices: number[];
  unused_indices: number[];
  issues: CitationIssue[];
  coverage: number;
}

function extractQueryTerms(question: string): string[] {
  const seen = new Set<string>();
  const terms: string[] = [];
  for (const tok of tokenize(question)) {
    if (STOPWORDS.has(tok) || tok.length < 2) continue;
    if (!seen.has(tok)) {
      seen.add(tok);
      terms.push(tok);
    }
  }
  return terms;
}

function nodeTermBag(node: GraphNode, synonyms: Record<string, string[]>): Set<string> {
  const bag = new Set<string>();
  for (const key of ["name", "title", "id", "node_id", "type", "label"] as const) {
    const val = node[key];
    if (typeof val === "string") {
      for (const tok of tokenize(val)) bag.add(tok);
    }
  }
  if (Array.isArray(node.aliases)) {
    for (const a of node.aliases) {
      if (typeof a === "string") {
        for (const tok of tokenize(a)) bag.add(tok);
      }
    }
  }
  const expanded = new Set(bag);
  for (const [key, values] of Object.entries(synonyms)) {
    const group = new Set(tokenize(key));
    for (const v of values) {
      for (const tok of tokenize(v)) group.add(tok);
    }
    let intersects = false;
    for (const t of group) {
      if (bag.has(t)) {
        intersects = true;
        break;
      }
    }
    if (intersects) {
      for (const t of group) expanded.add(t);
    }
  }
  return expanded;
}

function connectedComponents(
  targetIds: string[],
  adj: Map<string, Array<[string, GraphEdge]>>,
  depth: number,
): string[][] {
  if (targetIds.length === 0) return [];
  const targets = Array.from(new Set(targetIds)).sort(cmpStr);
  const targetSet = new Set(targets);

  const tAdj = new Map<string, Set<string>>();
  for (const tid of targets) tAdj.set(tid, new Set());

  for (const start of targets) {
    const visited = new Map<string, number>([[start, 0]]);
    const queue: Array<[string, number]> = [[start, 0]];
    let head = 0;
    while (head < queue.length) {
      const next = queue[head++];
      if (!next) break;
      const [curr, d] = next;
      if (d >= depth) continue;
      for (const [nxt] of adj.get(curr) ?? []) {
        if (!visited.has(nxt)) {
          visited.set(nxt, d + 1);
          if (targetSet.has(nxt) && nxt !== start) {
            tAdj.get(start)?.add(nxt);
            tAdj.get(nxt)?.add(start);
          }
          queue.push([nxt, d + 1]);
        }
      }
    }
  }

  const seen = new Set<string>();
  const components: string[][] = [];
  for (const tid of targets) {
    if (seen.has(tid)) continue;
    const comp: string[] = [];
    const q: string[] = [tid];
    seen.add(tid);
    let head = 0;
    while (head < q.length) {
      const curr = q[head++];
      if (curr === undefined) break;
      comp.push(curr);
      for (const nxt of Array.from(tAdj.get(curr) ?? []).sort(cmpStr)) {
        if (!seen.has(nxt)) {
          seen.add(nxt);
          q.push(nxt);
        }
      }
    }
    components.push(comp.sort(cmpStr));
  }
  return components;
}

export function checkAnswerableFromData(
  question: string,
  nodes: GraphNode[],
  edges: GraphEdge[],
  opts: {
    terms?: string[];
    depth?: number;
    minCoverage?: number;
    schema?: SchemaLike;
    synonyms?: Record<string, string[]>;
  } = {},
): AnswerabilityReport {
  const depth = opts.depth ?? 2;
  const minCoverage = opts.minCoverage ?? 0.5;
  const targetTerms = opts.terms ?? extractQueryTerms(question);

  const normTerms: string[] = [];
  const seenTerms = new Set<string>();
  for (const t of targetTerms) {
    const cleaned = t.trim().toLowerCase();
    if (cleaned && !seenTerms.has(cleaned)) {
      seenTerms.add(cleaned);
      normTerms.push(cleaned);
    }
  }

  if (normTerms.length === 0) {
    return {
      question,
      answerable: false,
      coverage: 0,
      matched_terms: [],
      missing_terms: [],
      entity_ids: [],
      connected: false,
      components: [],
      reasons: ["no_terms_extracted"],
    };
  }

  const synMap = extractSynonyms(opts.schema, opts.synonyms);
  const nodeBags = nodes
    .map((node) => ({ id: extractNodeId(node), bag: nodeTermBag(node, synMap) }))
    .filter((entry) => entry.id.length > 0)
    .sort((a, b) => cmpStr(a.id, b.id));

  const matchedTerms: string[] = [];
  const missingTerms: string[] = [];
  const matchedEntities = new Set<string>();

  for (const term of normTerms) {
    const termToks = tokenize(term);
    if (termToks.length === 0) {
      missingTerms.push(term);
      continue;
    }
    const hits = nodeBags.filter((entry) => termToks.every((tok) => entry.bag.has(tok)));
    if (hits.length > 0) {
      matchedTerms.push(term);
      for (const h of hits) matchedEntities.add(h.id);
    } else {
      missingTerms.push(term);
    }
  }

  const coverage = matchedTerms.length / normTerms.length;
  const activeEdges = edges.filter((e) => e.is_current !== false);
  const adj = buildAdjacency(activeEdges);
  const entityIds = Array.from(matchedEntities).sort(cmpStr);
  const components = connectedComponents(entityIds, adj, Math.max(1, depth));
  const connected = components.length <= 1 && entityIds.length > 0;

  const reasons: string[] = [];
  if (coverage < minCoverage) {
    reasons.push(`insufficient_coverage:${coverage.toFixed(2)}<${minCoverage.toFixed(2)}`);
  }
  if (missingTerms.length > 0) {
    reasons.push(`missing_terms:${missingTerms.join(",")}`);
  }
  if (entityIds.length > 1 && !connected) {
    reasons.push(`disconnected_entities:${components.length}_components`);
  }
  if (entityIds.length === 0) {
    reasons.push("no_matching_entities");
  }

  return {
    question,
    answerable: coverage >= minCoverage && connected,
    coverage: round6(coverage),
    matched_terms: matchedTerms,
    missing_terms: missingTerms,
    entity_ids: entityIds,
    connected,
    components,
    reasons,
  };
}

export async function checkAnswerable(
  store: GraphStoreLike,
  ns: string,
  question: string,
  opts: {
    terms?: string[];
    depth?: number;
    minCoverage?: number;
    schema?: SchemaLike;
    synonyms?: Record<string, string[]>;
  } = {},
): Promise<AnswerabilityReport> {
  const { nodes, edges } = await loadGraphFromStore(store, ns);
  return checkAnswerableFromData(question, nodes, edges, opts);
}

function extractCitationIndices(text: string): number[] {
  const indices: number[] = [];
  for (const match of text.matchAll(CITATION_BRACKET_RE)) {
    for (const part of (match[1] ?? "").split(",")) {
      const trimmed = part.trim();
      if (/^\d+$/.test(trimmed)) indices.push(Number(trimmed));
    }
  }
  return indices;
}

function evidenceText(item: unknown): string {
  if (typeof item === "string") return item;
  if (item && typeof item === "object") {
    const rec = item as Record<string, unknown>;
    for (const key of ["quote", "text", "content", "summary"]) {
      if (typeof rec[key] === "string") return rec[key] as string;
    }
  }
  return "";
}

export function checkCitations(
  answer: string,
  evidence: unknown[],
  opts: { requireCitations?: boolean; checkOverlap?: boolean } = {},
): CitationReport {
  const citedIndices = Array.from(new Set(extractCitationIndices(answer))).sort((a, b) => a - b);
  const maxIdx = evidence.length;
  const validIndices: number[] = [];
  const invalidIndices: number[] = [];
  const issues: CitationIssue[] = [];

  for (const idx of citedIndices) {
    if (idx >= 1 && idx <= maxIdx) {
      validIndices.push(idx);
    } else {
      invalidIndices.push(idx);
      issues.push({
        code: "citation_out_of_range",
        index: idx,
        message: `Citation [${idx}] does not exist (evidence count: ${maxIdx}).`,
      });
    }
  }

  if (opts.requireCitations && citedIndices.length === 0) {
    issues.push({
      code: "missing_citations",
      index: null,
      message: "Answer contains no [n] citations.",
    });
  }

  if (opts.checkOverlap && validIndices.length > 0) {
    const sentences = answer
      .split(/(?<=[.!?])\s+/)
      .map((s) => s.trim())
      .filter(Boolean);
    for (const sent of sentences) {
      const sentCites = extractCitationIndices(sent).filter((i) => i >= 1 && i <= maxIdx);
      if (sentCites.length === 0) continue;
      const sentClean = sent.replace(CITATION_BRACKET_RE, "");
      const sentTerms = new Set(
        tokenize(sentClean).filter((t) => !STOPWORDS.has(t) && t.length >= 2),
      );
      if (sentTerms.size === 0) continue;
      const evTerms = new Set<string>();
      for (const ci of sentCites) {
        for (const t of tokenize(evidenceText(evidence[ci - 1]))) {
          if (!STOPWORDS.has(t)) evTerms.add(t);
        }
      }
      let overlap = false;
      for (const t of sentTerms) {
        if (evTerms.has(t)) {
          overlap = true;
          break;
        }
      }
      if (!overlap) {
        issues.push({
          code: "unsupported_citation",
          index: sentCites[0] ?? null,
          message: `Citation [${sentCites.join(", ")}] shares no content terms with claim: ${sentClean.trim().slice(0, 80)}`,
        });
      }
    }
  }

  const unusedIndices: number[] = [];
  for (let i = 1; i <= maxIdx; i++) {
    if (!validIndices.includes(i)) unusedIndices.push(i);
  }
  const coverage = maxIdx > 0 ? validIndices.length / maxIdx : 0;
  const valid = !issues.some(
    (issue) =>
      issue.code === "citation_out_of_range" ||
      issue.code === "missing_citations" ||
      issue.code === "unsupported_citation",
  );

  return {
    valid,
    cited_indices: citedIndices,
    valid_indices: validIndices,
    invalid_indices: invalidIndices,
    unused_indices: unusedIndices,
    issues,
    coverage: round6(coverage),
  };
}
