/**
 * Deterministic retrieval, traversal, bitemporal filtering, reranking, and packing.
 * Parity target: src/tigermem/retrieval.py
 */

import { ValidationError } from "./errors.js";

export const DEFAULT_SKIP_HUBS = 50;
export const DEFAULT_BM25_K1 = 1.5;
export const DEFAULT_BM25_B = 0.75;
export const DEFAULT_PPR_DAMPING = 0.85;
export const DEFAULT_PPR_ITERATIONS = 20;

export const VALID_SEEDS = ["bm25", "synonyms", "embeddings", "tigervector"] as const;
export const VALID_TRAVERSALS = ["bfs", "dfs", "ppr"] as const;
export const VALID_RERANKS = ["off", "lexical", "embeddings"] as const;
export const VALID_VALID_MODES = ["overlaps", "starts"] as const;
export const VALID_DIRECTIONS = ["both", "out", "in"] as const;

export type SeedTier = (typeof VALID_SEEDS)[number];
export type TraversalTier = (typeof VALID_TRAVERSALS)[number];
export type RerankTier = (typeof VALID_RERANKS)[number];
export type ValidMode = (typeof VALID_VALID_MODES)[number];
export type Direction = (typeof VALID_DIRECTIONS)[number];
export type TimestampInput = string | number | Date | null | undefined;

export interface GraphNode {
  id?: string;
  node_id?: string;
  label?: string;
  type?: string;
  name?: string;
  title?: string;
  text?: string;
  summary?: string;
  quote?: string;
  content?: string;
  rationale?: string;
  aliases?: string[];
  source_id?: string;
  chunk_id?: string;
  event_time?: TimestampInput;
  created_at?: TimestampInput;
  updated_at?: TimestampInput;
  known_at?: TimestampInput;
  ingested_at?: TimestampInput;
  properties?: Record<string, unknown>;
  [key: string]: unknown;
}

export interface EvidenceRef {
  source_id?: string;
  [key: string]: unknown;
}

export interface GraphEdge {
  id?: string;
  edge_id?: string;
  from_entity?: string;
  from_id?: string;
  from?: string;
  to_entity?: string;
  to_id?: string;
  to?: string;
  type?: string;
  edge_type?: string;
  revision?: number;
  is_current?: boolean;
  valid_from?: TimestampInput;
  valid_to?: TimestampInput;
  event_time?: TimestampInput;
  ended_at?: TimestampInput;
  invalidated_at?: TimestampInput;
  known_at?: TimestampInput;
  ingested_at?: TimestampInput;
  recorded_at?: TimestampInput;
  created_at?: TimestampInput;
  source_id?: string;
  evidence?: EvidenceRef[];
  properties?: Record<string, unknown>;
  [key: string]: unknown;
}

export interface EmbedderLike {
  embed(texts: string[]): number[][] | Promise<number[][]>;
}

export interface SchemaLike {
  synonyms?: Record<string, string[]>;
}

export interface GraphStoreLike {
  matchNodes?(
    ns: string,
    opts?: { label?: string | null } | string | null,
  ): GraphNode[] | Promise<GraphNode[]>;
  match_nodes?(ns: string, label?: string | null): GraphNode[] | Promise<GraphNode[]>;
  matchEdges?(ns: string, opts?: { currentOnly?: boolean }): GraphEdge[] | Promise<GraphEdge[]>;
  match_edges?(ns: string, opts?: { current_only?: boolean }): GraphEdge[] | Promise<GraphEdge[]>;
  vectorSearch?(
    ns: string,
    queryVec: readonly number[],
    opts?: {
      topK?: number;
      expandDepth?: number;
      maxNeighbors?: number;
      currentOnly?: boolean;
      edgeTypes?: string[];
    },
  ):
    | Array<{ node_id?: string; id?: string; score?: number }>
    | Promise<Array<{ node_id?: string; id?: string; score?: number }>>;
}

export interface ScoreParts {
  seed_score: number;
  traversal_score: number;
  rerank_score: number;
  recency_factor: number;
  diversity_penalty: number;
  total_score: number;
  seed_method: string;
  hop_distance: number;
  hub_skipped: boolean;
}

export interface RetrievalItem {
  kind: "source" | "graph";
  id: string;
  text: string;
  score: number;
  tokens: number;
  metadata: Record<string, unknown>;
  score_parts?: ScoreParts;
}

export interface RetrievalResult {
  query: string;
  items: RetrievalItem[];
  context: string;
  total_tokens: number;
  budget_tokens: number | null;
  tiers: { seeds: string; traversal: string; rerank: string };
  skipped_hubs: string[];
  subgraph?: { nodes: GraphNode[]; edges: GraphEdge[] };
}

export interface SearchHit {
  id: string;
  kind: "entity" | "passage";
  type: string;
  text: string;
  score: number;
  metadata: Record<string, unknown>;
}

export interface NeighborEntry {
  entity_id: string;
  direction: "out" | "in";
  relation_id: string;
  relation_type: string;
  revision: number;
  edge: GraphEdge;
}

export interface PathResult {
  from_id: string;
  to_id: string;
  found: boolean;
  nodes: string[];
  edges: GraphEdge[];
  hops: number;
}

export interface RetrieveOptions {
  seeds?: SeedTier;
  traversal?: TraversalTier;
  rerank?: RerankTier;
  depth?: number;
  maxNodes?: number;
  skipHubs?: number;
  types?: string[];
  relationTypes?: string[];
  sourceIds?: string[];
  asOf?: TimestampInput;
  knownAt?: TimestampInput;
  validFrom?: TimestampInput;
  validTo?: TimestampInput;
  validMode?: ValidMode;
  includeInvalidated?: boolean;
  includeSubgraph?: boolean;
  diversity?: number;
  halfLifeDays?: number | null;
  referenceTime?: TimestampInput;
  budgetTokens?: number | null;
  maxPassages?: number | null;
  numbered?: boolean;
  numberPassagesOnly?: boolean;
  explain?: boolean;
  schema?: SchemaLike;
  synonyms?: Record<string, string[]>;
  embedder?: EmbedderLike;
}

function normalizeText(text: string): string {
  return text.normalize("NFC");
}

export function round6(value: number): number {
  const rounded = Math.round(value * 1_000_000) / 1_000_000;
  return Object.is(rounded, -0) ? 0 : rounded;
}

function cmpStr(a: string, b: string): number {
  return a < b ? -1 : a > b ? 1 : 0;
}

export function tokenize(text: string): string[] {
  if (!text) return [];
  return text.toLowerCase().match(/[a-z0-9]+/g) ?? [];
}

export function estimateTokens(text: string): number {
  if (!text) return 0;
  return Math.max(1, Math.floor((text.length + 3) / 4));
}

export function parseTimestampMs(value: TimestampInput): number | null {
  if (value === null || value === undefined) return null;
  if (value instanceof Date) {
    const ms = value.getTime();
    if (Number.isNaN(ms)) throw new Error("Invalid Date timestamp");
    return Math.trunc(ms);
  }
  if (typeof value === "number") {
    if (!Number.isFinite(value)) throw new Error(`Invalid timestamp: ${value}`);
    return Math.abs(value) >= 1_000_000_000_000 ? Math.trunc(value) : Math.trunc(value * 1000);
  }
  if (typeof value === "string") {
    const raw = value.trim();
    if (!raw) return null;
    // Normalize bare date or naive ISO timestamp to UTC.
    const hasTz = /[zZ]|[+-]\d{2}:\d{2}$/.test(raw);
    const iso = hasTz ? raw : raw.includes("T") ? `${raw}Z` : `${raw}T00:00:00Z`;
    const ms = Date.parse(iso);
    if (Number.isNaN(ms)) throw new Error(`Invalid ISO timestamp: ${raw}`);
    return Math.trunc(ms);
  }
  throw new Error(`Unsupported timestamp type: ${typeof value}`);
}

function cosineSimilarity(a: number[], b: number[]): number {
  if (a.length !== b.length || a.length === 0) return 0;
  let dot = 0;
  let normA = 0;
  let normB = 0;
  for (let i = 0; i < a.length; i++) {
    const ai = a[i] ?? 0;
    const bi = b[i] ?? 0;
    dot += ai * bi;
    normA += ai * ai;
    normB += bi * bi;
  }
  const denom = Math.sqrt(normA) * Math.sqrt(normB);
  return denom === 0 ? 0 : dot / denom;
}

function jaccardTokens(a: string[], b: string[]): number {
  const setA = new Set(a);
  const setB = new Set(b);
  if (setA.size === 0 || setB.size === 0) return 0;
  let inter = 0;
  for (const t of setA) {
    if (setB.has(t)) inter++;
  }
  return inter / (setA.size + setB.size - inter);
}

export function bm25Scores(
  queryTokens: string[],
  docsTokens: string[][],
  k1 = DEFAULT_BM25_K1,
  b = DEFAULT_BM25_B,
): number[] {
  const nDocs = docsTokens.length;
  if (nDocs === 0 || queryTokens.length === 0) {
    return new Array<number>(nDocs).fill(0);
  }
  let totalLen = 0;
  for (const d of docsTokens) totalLen += d.length;
  const avgdl = totalLen / nDocs;
  if (avgdl === 0) {
    return new Array<number>(nDocs).fill(0);
  }

  const uniqueQuery = Array.from(new Set(queryTokens)).sort(cmpStr);
  const df = new Map<string, number>();
  const docTfs: Map<string, number>[] = [];

  for (const tokens of docsTokens) {
    const tf = new Map<string, number>();
    for (const tok of tokens) {
      tf.set(tok, (tf.get(tok) ?? 0) + 1);
    }
    docTfs.push(tf);
    for (const tok of uniqueQuery) {
      if (tf.has(tok)) {
        df.set(tok, (df.get(tok) ?? 0) + 1);
      }
    }
  }

  const scores: number[] = [];
  for (let i = 0; i < nDocs; i++) {
    const tf = docTfs[i] ?? new Map<string, number>();
    const dl = docsTokens[i]?.length ?? 0;
    let score = 0;
    for (const tok of uniqueQuery) {
      const freq = tf.get(tok) ?? 0;
      if (freq === 0) continue;
      const docFreq = df.get(tok) ?? 0;
      const idf = Math.log((nDocs - docFreq + 0.5) / (docFreq + 0.5) + 1.0);
      const denom = freq + k1 * (1.0 - b + b * (dl / avgdl));
      score += idf * ((freq * (k1 + 1.0)) / denom);
    }
    scores.push(score);
  }
  return scores;
}

export function expandQuerySynonyms(
  queryTokens: string[],
  synonyms?: Record<string, string[]> | null,
): string[] {
  const expanded = [...queryTokens];
  if (!synonyms) return expanded;

  const normMap = new Map<string, string[]>();
  for (const [key, values] of Object.entries(synonyms)) {
    const keyTokens = tokenize(key);
    const allTerms = [key, ...values];
    for (const term of allTerms) {
      for (const tok of tokenize(term)) {
        let list = normMap.get(tok);
        if (!list) {
          list = [];
          normMap.set(tok, list);
        }
        for (const t of keyTokens) {
          if (!list.includes(t)) list.push(t);
        }
        for (const v of values) {
          for (const vt of tokenize(v)) {
            if (!list.includes(vt)) list.push(vt);
          }
        }
      }
    }
  }

  const seen = new Set(expanded);
  for (const tok of queryTokens) {
    for (const syn of normMap.get(tok) ?? []) {
      if (!seen.has(syn)) {
        seen.add(syn);
        expanded.push(syn);
      }
    }
  }
  return expanded;
}

export function extractNodeId(node: GraphNode): string {
  return String(node.id ?? node.node_id ?? "");
}

function extractNodeType(node: GraphNode): string {
  return String(node.type ?? node.label ?? "Entity");
}

function extractNodeText(node: GraphNode): string {
  const parts: string[] = [];
  for (const key of [
    "name",
    "title",
    "text",
    "summary",
    "quote",
    "content",
    "rationale",
  ] as const) {
    const val = node[key];
    if (typeof val === "string" && val.trim()) {
      parts.push(val.trim());
    }
  }
  if (Array.isArray(node.aliases)) {
    for (const a of node.aliases) {
      if (a) parts.push(String(a));
    }
  }
  if (node.properties && typeof node.properties === "object") {
    for (const k of Object.keys(node.properties).sort(cmpStr)) {
      const v = node.properties[k];
      if (typeof v === "string" || typeof v === "number" || typeof v === "boolean") {
        parts.push(`${k} ${v}`);
      }
    }
  }
  return normalizeText(parts.join(" "));
}

function isPassageNode(node: GraphNode): boolean {
  const label = String(node.label ?? node.type ?? "").toLowerCase();
  if (
    label === "chunk" ||
    label === "sourceversion" ||
    label === "passage" ||
    label === "source_passage"
  ) {
    return true;
  }
  if ("text" in node && "chunk_id" in node) return true;
  if (extractNodeId(node).includes(":chunk:")) return true;
  return false;
}

export function edgeId(edge: GraphEdge): string {
  return String(edge.id ?? edge.edge_id ?? "");
}

export function edgeFrom(edge: GraphEdge): string {
  return String(edge.from_entity ?? edge.from_id ?? edge.from ?? "");
}

export function edgeTo(edge: GraphEdge): string {
  return String(edge.to_entity ?? edge.to_id ?? edge.to ?? "");
}

export function edgeType(edge: GraphEdge): string {
  return String(edge.type ?? edge.edge_type ?? "");
}

function edgeSourceIds(edge: GraphEdge): Set<string> {
  const out = new Set<string>();
  if (typeof edge.source_id === "string" && edge.source_id) {
    out.add(edge.source_id);
  }
  if (Array.isArray(edge.evidence)) {
    for (const ev of edge.evidence) {
      if (ev && typeof ev.source_id === "string" && ev.source_id) {
        out.add(ev.source_id);
      }
    }
  }
  return out;
}

function edgeText(edge: GraphEdge, nodeMap: Map<string, GraphNode>): string {
  const fromId = edgeFrom(edge);
  const toId = edgeTo(edge);
  const fromName = String(nodeMap.get(fromId)?.name ?? fromId);
  const toName = String(nodeMap.get(toId)?.name ?? toId);
  const parts = [fromName, edgeType(edge), toName];
  if (edge.properties && typeof edge.properties === "object") {
    for (const k of Object.keys(edge.properties).sort(cmpStr)) {
      const v = edge.properties[k];
      if (typeof v === "string" || typeof v === "number" || typeof v === "boolean") {
        parts.push(`${k}=${v}`);
      }
    }
  }
  return normalizeText(parts.join(" "));
}

function edgeValidFromMs(edge: GraphEdge): number | null {
  for (const key of ["valid_from", "event_time", "created_at"] as const) {
    if (edge[key] !== undefined && edge[key] !== null) {
      return parseTimestampMs(edge[key]);
    }
  }
  return null;
}

function edgeValidToMs(edge: GraphEdge): number | null {
  for (const key of ["valid_to", "ended_at"] as const) {
    if (edge[key] !== undefined && edge[key] !== null) {
      return parseTimestampMs(edge[key]);
    }
  }
  return null;
}

function edgeKnownAtMs(edge: GraphEdge): number | null {
  for (const key of ["known_at", "ingested_at", "recorded_at", "created_at"] as const) {
    if (edge[key] !== undefined && edge[key] !== null) {
      return parseTimestampMs(edge[key]);
    }
  }
  return null;
}

export function isEdgeVisible(
  edge: GraphEdge,
  opts: {
    asOfMs?: number | null;
    knownAtMs?: number | null;
    validFromMs?: number | null;
    validToMs?: number | null;
    validMode?: ValidMode;
    includeInvalidated?: boolean;
    relationTypes?: string[] | undefined;
    sourceIds?: string[] | undefined;
  } = {},
): boolean {
  const validMode = opts.validMode ?? "overlaps";
  if (!(VALID_VALID_MODES as readonly string[]).includes(validMode)) {
    throw new Error(`Invalid validMode: ${validMode}`);
  }

  if (opts.relationTypes && opts.relationTypes.length > 0) {
    const allowed = new Set(opts.relationTypes.map((r) => r.toUpperCase()));
    if (!allowed.has(edgeType(edge).toUpperCase())) return false;
  }

  if (opts.sourceIds && opts.sourceIds.length > 0) {
    const allowed = new Set(opts.sourceIds);
    let found = false;
    for (const s of edgeSourceIds(edge)) {
      if (allowed.has(s)) {
        found = true;
        break;
      }
    }
    if (!found) return false;
  }

  const knownAtMs = opts.knownAtMs ?? null;
  const asOfMs = opts.asOfMs ?? null;
  const validFromMs = opts.validFromMs ?? null;
  const validToMs = opts.validToMs ?? null;
  const includeInvalidated = opts.includeInvalidated ?? false;

  if (knownAtMs !== null) {
    const ek = edgeKnownAtMs(edge);
    if (ek !== null && ek > knownAtMs) return false;
  }

  const isHistorical = asOfMs !== null || knownAtMs !== null;
  const isCurrent = edge.is_current !== false;
  if (!includeInvalidated && !isHistorical && !isCurrent) {
    return false;
  }

  const evStart = edgeValidFromMs(edge);
  const evEnd = edgeValidToMs(edge);

  if (asOfMs !== null) {
    if (evStart !== null && evStart > asOfMs) return false;
    if (evEnd !== null && asOfMs >= evEnd) return false;
    if (evEnd === null && !isCurrent && !includeInvalidated && knownAtMs === null) {
      return false;
    }
  }

  if (validFromMs !== null || validToMs !== null) {
    if (validMode === "starts") {
      if (evStart === null) return false;
      if (validFromMs !== null && evStart < validFromMs) return false;
      if (validToMs !== null && evStart >= validToMs) return false;
    } else {
      if (validToMs !== null && evStart !== null && evStart >= validToMs) return false;
      if (validFromMs !== null && evEnd !== null && evEnd <= validFromMs) return false;
    }
  }

  return true;
}

function dedupeCurrentEdges(
  edges: GraphEdge[],
  asOfMs: number | null,
  knownAtMs: number | null,
): GraphEdge[] {
  if (asOfMs === null && knownAtMs === null) return [...edges];
  const byId = new Map<string, GraphEdge>();
  const noId: GraphEdge[] = [];
  for (const edge of edges) {
    const eid = edgeId(edge);
    if (!eid) {
      noId.push(edge);
      continue;
    }
    const prev = byId.get(eid);
    if (!prev || Number(edge.revision ?? 0) >= Number(prev.revision ?? 0)) {
      byId.set(eid, edge);
    }
  }
  const sorted = Array.from(byId.values()).sort((a, b) => {
    const c = cmpStr(edgeId(a), edgeId(b));
    return c !== 0 ? c : Number(a.revision ?? 0) - Number(b.revision ?? 0);
  });
  return [...sorted, ...noId];
}

export function buildAdjacency(edges: GraphEdge[]): Map<string, Array<[string, GraphEdge]>> {
  const adj = new Map<string, Array<[string, GraphEdge]>>();
  for (const edge of edges) {
    const u = edgeFrom(edge);
    const v = edgeTo(edge);
    if (!u || !v) continue;
    let lu = adj.get(u);
    if (!lu) {
      lu = [];
      adj.set(u, lu);
    }
    lu.push([v, edge]);
    if (u !== v) {
      let lv = adj.get(v);
      if (!lv) {
        lv = [];
        adj.set(v, lv);
      }
      lv.push([u, edge]);
    }
  }
  for (const list of adj.values()) {
    list.sort((a, b) => {
      const c1 = cmpStr(a[0], b[0]);
      if (c1 !== 0) return c1;
      const c2 = cmpStr(edgeId(a[1]), edgeId(b[1]));
      if (c2 !== 0) return c2;
      return Number(a[1].revision ?? 0) - Number(b[1].revision ?? 0);
    });
  }
  return adj;
}

function traverseBfs(
  seedScores: Map<string, number>,
  adj: Map<string, Array<[string, GraphEdge]>>,
  maxDepth: number,
  maxNodes: number,
  skipHubs: number,
): { scores: Map<string, number>; depths: Map<string, number>; skippedHubs: string[] } {
  const depths = new Map<string, number>();
  const scores = new Map<string, number>();
  const skippedHubs: string[] = [];
  const queue: Array<[string, number]> = [];

  const orderedSeeds = Array.from(seedScores.keys()).sort((a, b) => {
    const diff = (seedScores.get(b) ?? 0) - (seedScores.get(a) ?? 0);
    return diff !== 0 ? diff : cmpStr(a, b);
  });

  for (const nid of orderedSeeds) {
    depths.set(nid, 0);
    scores.set(nid, seedScores.get(nid) ?? 0);
    queue.push([nid, 0]);
  }

  let head = 0;
  while (head < queue.length && depths.size <= maxNodes) {
    const next = queue[head++];
    if (!next) break;
    const [curr, depth] = next;
    if (depth >= maxDepth) continue;
    const nbrs = adj.get(curr) ?? [];
    if (skipHubs > 0 && nbrs.length >= skipHubs) {
      if (!skippedHubs.includes(curr)) skippedHubs.push(curr);
      continue;
    }
    for (const [nxt] of nbrs) {
      if (!depths.has(nxt)) {
        if (depths.size >= maxNodes) break;
        depths.set(nxt, depth + 1);
        scores.set(nxt, (scores.get(curr) ?? 0) * 0.5);
        queue.push([nxt, depth + 1]);
      }
    }
  }

  skippedHubs.sort(cmpStr);
  return { scores, depths, skippedHubs };
}

function traverseDfs(
  seedScores: Map<string, number>,
  adj: Map<string, Array<[string, GraphEdge]>>,
  maxDepth: number,
  maxNodes: number,
  skipHubs: number,
): { scores: Map<string, number>; depths: Map<string, number>; skippedHubs: string[] } {
  const depths = new Map<string, number>();
  const scores = new Map<string, number>();
  const skippedHubs: string[] = [];

  const orderedSeeds = Array.from(seedScores.keys()).sort((a, b) => {
    const diff = (seedScores.get(b) ?? 0) - (seedScores.get(a) ?? 0);
    return diff !== 0 ? diff : cmpStr(a, b);
  });

  for (const nid of orderedSeeds) {
    if (!depths.has(nid) && depths.size < maxNodes) {
      depths.set(nid, 0);
      scores.set(nid, seedScores.get(nid) ?? 0);
    }
  }

  const stack: Array<[string, number]> = orderedSeeds
    .filter((nid) => depths.has(nid))
    .reverse()
    .map((nid) => [nid, 0]);

  while (stack.length > 0 && depths.size <= maxNodes) {
    const entry = stack.pop();
    if (!entry) break;
    const [curr, depth] = entry;
    if (depth >= maxDepth) continue;
    const nbrs = adj.get(curr) ?? [];
    if (skipHubs > 0 && nbrs.length >= skipHubs) {
      if (!skippedHubs.includes(curr)) skippedHubs.push(curr);
      continue;
    }
    for (let i = nbrs.length - 1; i >= 0; i--) {
      const nbr = nbrs[i];
      if (!nbr) continue;
      const [nxt] = nbr;
      if (!depths.has(nxt)) {
        if (depths.size >= maxNodes) break;
        depths.set(nxt, depth + 1);
        scores.set(nxt, (scores.get(curr) ?? 0) * 0.5);
        stack.push([nxt, depth + 1]);
      }
    }
  }

  skippedHubs.sort(cmpStr);
  return { scores, depths, skippedHubs };
}

function traversePpr(
  seedScores: Map<string, number>,
  adj: Map<string, Array<[string, GraphEdge]>>,
  maxDepth: number,
  maxNodes: number,
  skipHubs: number,
  damping = DEFAULT_PPR_DAMPING,
  iterations = DEFAULT_PPR_ITERATIONS,
): { scores: Map<string, number>; depths: Map<string, number>; skippedHubs: string[] } {
  const { depths, skippedHubs } = traverseBfs(seedScores, adj, maxDepth, maxNodes, skipHubs);
  const skippedSet = new Set(skippedHubs);
  const nodes = Array.from(depths.keys()).sort(cmpStr);
  if (nodes.length === 0) {
    return { scores: new Map(), depths, skippedHubs };
  }

  let totalSeed = 0;
  for (const n of nodes) {
    totalSeed += Math.max(0, seedScores.get(n) ?? 0);
  }
  const personalization = new Map<string, number>();
  for (const n of nodes) {
    personalization.set(
      n,
      totalSeed <= 0 ? 1 / nodes.length : Math.max(0, seedScores.get(n) ?? 0) / totalSeed,
    );
  }

  const nodeSet = new Set(nodes);
  const activeNbrs = new Map<string, string[]>();
  for (const n of nodes) {
    if (skippedSet.has(n)) {
      activeNbrs.set(n, []);
      continue;
    }
    const nbrSet = new Set<string>();
    for (const [nxt] of adj.get(n) ?? []) {
      if (nodeSet.has(nxt) && nxt !== n) nbrSet.add(nxt);
    }
    activeNbrs.set(n, Array.from(nbrSet).sort(cmpStr));
  }

  let rank = new Map(personalization);
  for (let it = 0; it < iterations; it++) {
    const nextRank = new Map<string, number>();
    for (const n of nodes) {
      nextRank.set(n, (1 - damping) * (personalization.get(n) ?? 0));
    }
    let dangling = 0;
    for (const n of nodes) {
      const nbrs = activeNbrs.get(n) ?? [];
      if (nbrs.length === 0) {
        dangling += rank.get(n) ?? 0;
      } else {
        const share = (damping * (rank.get(n) ?? 0)) / nbrs.length;
        for (const nxt of nbrs) {
          nextRank.set(nxt, (nextRank.get(nxt) ?? 0) + share);
        }
      }
    }
    if (dangling > 0) {
      for (const n of nodes) {
        nextRank.set(
          n,
          (nextRank.get(n) ?? 0) + damping * dangling * (personalization.get(n) ?? 0),
        );
      }
    }
    rank = nextRank;
  }

  return { scores: rank, depths, skippedHubs };
}

function recencyFactor(
  timestampMs: number | null,
  referenceMs: number | null,
  halfLifeDays: number | null,
): number {
  if (halfLifeDays === null || halfLifeDays <= 0 || timestampMs === null || referenceMs === null) {
    return 1.0;
  }
  const ageDays = Math.max(0, (referenceMs - timestampMs) / 86_400_000);
  return 0.5 ** (ageDays / halfLifeDays);
}

function applyDiversity(items: RetrievalItem[], diversity: number): RetrievalItem[] {
  if (diversity <= 0 || items.length <= 1) return items;
  const alpha = Math.max(0, Math.min(1, diversity));
  const remaining = [...items];
  const tokensMap = new Map<string, string[]>();
  for (const item of items) {
    tokensMap.set(item.id, tokenize(item.text));
  }
  const selected: RetrievalItem[] = [];

  while (remaining.length > 0) {
    let bestIdx = 0;
    let bestEff = -1e18;
    let bestPenalty = 0;
    for (let i = 0; i < remaining.length; i++) {
      const cand = remaining[i];
      if (!cand) continue;
      let penalty = 0;
      if (selected.length > 0) {
        let maxSim = 0;
        for (const prev of selected) {
          const sim = jaccardTokens(tokensMap.get(cand.id) ?? [], tokensMap.get(prev.id) ?? []);
          if (sim > maxSim) maxSim = sim;
        }
        penalty = alpha * maxSim * Math.abs(cand.score);
      }
      const eff = cand.score - penalty;
      const bestSoFar = remaining[bestIdx];
      if (
        eff > bestEff ||
        (eff === bestEff && bestSoFar !== undefined && cmpStr(cand.id, bestSoFar.id) < 0)
      ) {
        bestEff = eff;
        bestIdx = i;
        bestPenalty = penalty;
      }
    }
    const chosen = remaining.splice(bestIdx, 1)[0];
    if (!chosen) break;
    const newScore = chosen.score - bestPenalty;
    const newParts = chosen.score_parts
      ? {
          ...chosen.score_parts,
          diversity_penalty: bestPenalty,
          total_score: newScore,
        }
      : undefined;
    selected.push({
      ...chosen,
      score: newScore,
      ...(newParts ? { score_parts: newParts } : {}),
    });
  }
  return selected;
}

function formatContext(
  items: RetrievalItem[],
  numbered: boolean,
  numberPassagesOnly: boolean,
): string {
  const lines: string[] = [];
  let idx = 1;
  for (const item of items) {
    const prefix = item.kind === "source" ? "SOURCE" : "GRAPH";
    if (numbered && (!numberPassagesOnly || item.kind === "source")) {
      lines.push(`[${idx}] ${prefix} | ${item.text}`);
      idx++;
    } else {
      lines.push(`${prefix} | ${item.text}`);
    }
  }
  return lines.join("\n");
}

export function extractSynonyms(
  schema?: SchemaLike,
  synonyms?: Record<string, string[]>,
): Record<string, string[]> {
  const merged: Record<string, string[]> = {};
  if (synonyms) {
    for (const [k, vals] of Object.entries(synonyms)) {
      merged[k] = [...vals];
    }
  }
  if (schema?.synonyms) {
    for (const [k, vals] of Object.entries(schema.synonyms)) {
      if (!merged[k]) merged[k] = [];
      for (const v of vals) {
        if (!merged[k].includes(v)) merged[k].push(v);
      }
    }
  }
  return merged;
}

function buildRetrieval(
  query: string,
  nodes: GraphNode[],
  edges: GraphEdge[],
  opts: RetrieveOptions,
  queryEmbedding: number[] | null,
  nodeEmbeddings: Map<string, number[]> | null,
  edgeEmbeddings: Map<string, number[]> | null,
  seedScoresOverride: Map<string, number> | null = null,
): RetrievalResult {
  const seeds = opts.seeds ?? "synonyms";
  const traversal = opts.traversal ?? "bfs";
  const rerank = opts.rerank ?? "off";
  const depth = opts.depth ?? 2;
  const maxNodes = opts.maxNodes ?? 100;
  const skipHubs = opts.skipHubs ?? DEFAULT_SKIP_HUBS;
  const validMode = opts.validMode ?? "overlaps";
  const includeInvalidated = opts.includeInvalidated ?? false;
  const includeSubgraph = opts.includeSubgraph ?? false;
  const diversity = opts.diversity ?? 0;
  const halfLifeDays = opts.halfLifeDays ?? null;
  const budgetTokens = opts.budgetTokens ?? null;
  const maxPassages = opts.maxPassages ?? null;
  const numbered = opts.numbered ?? false;
  const numberPassagesOnly = opts.numberPassagesOnly ?? false;
  const explain = opts.explain ?? false;

  if (!(VALID_SEEDS as readonly string[]).includes(seeds)) {
    throw new Error(`Invalid seeds tier: ${seeds}`);
  }
  if (!(VALID_TRAVERSALS as readonly string[]).includes(traversal)) {
    throw new Error(`Invalid traversal tier: ${traversal}`);
  }
  if (!(VALID_RERANKS as readonly string[]).includes(rerank)) {
    throw new Error(`Invalid rerank tier: ${rerank}`);
  }
  if (!(VALID_VALID_MODES as readonly string[]).includes(validMode)) {
    throw new Error(`Invalid validMode: ${validMode}`);
  }

  const asOfMs = parseTimestampMs(opts.asOf);
  const knownAtMs = parseTimestampMs(opts.knownAt);
  const validFromMs = parseTimestampMs(opts.validFrom);
  const validToMs = parseTimestampMs(opts.validTo);
  const refMs = opts.referenceTime !== undefined ? parseTimestampMs(opts.referenceTime) : asOfMs;

  const nodeMap = new Map<string, GraphNode>();
  for (const n of nodes) {
    const nid = extractNodeId(n);
    if (nid) nodeMap.set(nid, n);
  }

  const allowedTypes = opts.types ? new Set(opts.types.map((t) => t.toLowerCase())) : null;
  const allowedSources = opts.sourceIds ? new Set(opts.sourceIds) : null;

  const filteredEdges = edges.filter((e) =>
    isEdgeVisible(e, {
      asOfMs,
      knownAtMs,
      validFromMs,
      validToMs,
      validMode,
      includeInvalidated,
      relationTypes: opts.relationTypes,
      sourceIds: opts.sourceIds,
    }),
  );
  const visibleEdges = dedupeCurrentEdges(filteredEdges, asOfMs, knownAtMs);

  const baseQueryTokens = tokenize(query);
  const synMap = extractSynonyms(opts.schema, opts.synonyms);
  const effectiveQueryTokens =
    seeds === "synonyms" ? expandQuerySynonyms(baseQueryTokens, synMap) : baseQueryTokens;

  const sortedNodeIds = Array.from(nodeMap.keys()).sort(cmpStr);
  const nodeDocsTokens = sortedNodeIds.map((nid) => {
    const node = nodeMap.get(nid);
    return node ? tokenize(extractNodeText(node)) : [];
  });

  const seedScoresAll = new Map<string, number>();
  if (seeds === "tigervector") {
    if (!seedScoresOverride) {
      throw new ValidationError(
        "seeds='tigervector' requires a GraphStore implementing vectorSearch().",
        { field: "seeds" },
      );
    }
    for (const [nid, sc] of seedScoresOverride.entries()) {
      if (nodeMap.has(nid) && sc > 0) {
        seedScoresAll.set(nid, sc);
      }
    }
  } else if (seeds === "embeddings" && queryEmbedding && nodeEmbeddings) {
    for (const nid of sortedNodeIds) {
      const vec = nodeEmbeddings.get(nid);
      if (vec) {
        const sim = cosineSimilarity(queryEmbedding, vec);
        if (sim > 0) seedScoresAll.set(nid, sim);
      }
    }
  } else {
    const raw = bm25Scores(effectiveQueryTokens, nodeDocsTokens);
    for (let i = 0; i < sortedNodeIds.length; i++) {
      const nid = sortedNodeIds[i];
      const sc = raw[i] ?? 0;
      if (nid !== undefined && sc > 0) seedScoresAll.set(nid, sc);
    }
  }

  const seedScores = new Map<string, number>();
  for (const [nid, sc] of seedScoresAll.entries()) {
    const node = nodeMap.get(nid);
    if (!node) continue;
    if (allowedSources && isPassageNode(node) && typeof node.source_id === "string") {
      if (!allowedSources.has(node.source_id)) continue;
    }
    seedScores.set(nid, sc);
  }

  const adj = buildAdjacency(visibleEdges);
  const trav =
    traversal === "bfs"
      ? traverseBfs(seedScores, adj, depth, maxNodes, skipHubs)
      : traversal === "dfs"
        ? traverseDfs(seedScores, adj, depth, maxNodes, skipHubs)
        : traversePpr(seedScores, adj, depth, maxNodes, skipHubs);

  const skippedSet = new Set(trav.skippedHubs);
  const reachableSet = new Set(trav.depths.keys());

  let passageCandidates: RetrievalItem[] = [];
  for (const nid of Array.from(reachableSet).sort(cmpStr)) {
    const node = nodeMap.get(nid);
    if (!node || !isPassageNode(node)) continue;
    if (
      allowedSources &&
      typeof node.source_id === "string" &&
      !allowedSources.has(node.source_id)
    ) {
      continue;
    }
    const text = String(node.text ?? extractNodeText(node)).trim();
    if (!text) continue;
    const tsMs = parseTimestampMs(node.event_time ?? node.created_at);
    const rec = recencyFactor(tsMs, refMs, halfLifeDays);
    const seedSc = seedScores.get(nid) ?? 0;
    const travSc = trav.scores.get(nid) ?? 0;
    const baseSc = travSc * rec;
    passageCandidates.push({
      kind: "source",
      id: nid,
      text: normalizeText(text),
      score: baseSc,
      tokens: estimateTokens(text),
      metadata: {
        source_id: node.source_id ?? null,
        chunk_id: node.chunk_id ?? nid,
        type: extractNodeType(node),
      },
      ...(explain
        ? {
            score_parts: {
              seed_score: seedSc,
              traversal_score: travSc,
              rerank_score: 0,
              recency_factor: rec,
              diversity_penalty: 0,
              total_score: baseSc,
              seed_method: seeds,
              hop_distance: trav.depths.get(nid) ?? 0,
              hub_skipped: skippedSet.has(nid),
            },
          }
        : {}),
    });
  }

  let factCandidates: RetrievalItem[] = [];
  const seenEdges = new Set<string>();
  for (const edge of visibleEdges) {
    const u = edgeFrom(edge);
    const v = edgeTo(edge);
    if (skippedSet.has(u) || skippedSet.has(v)) continue;
    if (!reachableSet.has(u) && !reachableSet.has(v)) continue;
    if (allowedTypes) {
      const uType = extractNodeType(nodeMap.get(u) ?? {}).toLowerCase();
      const vType = extractNodeType(nodeMap.get(v) ?? {}).toLowerCase();
      if (!allowedTypes.has(uType) && !allowedTypes.has(vType)) continue;
    }
    const eid = edgeId(edge);
    const rev = Number(edge.revision ?? 1);
    const key = `${eid}#${rev}`;
    if (seenEdges.has(key)) continue;
    seenEdges.add(key);

    const text = edgeText(edge, nodeMap);
    const tsMs = edgeValidFromMs(edge) ?? edgeKnownAtMs(edge);
    const rec = recencyFactor(tsMs, refMs, halfLifeDays);
    const seedSc = Math.max(seedScores.get(u) ?? 0, seedScores.get(v) ?? 0);
    const travSc = Math.max(trav.scores.get(u) ?? 0, trav.scores.get(v) ?? 0);
    const hop = Math.min(trav.depths.get(u) ?? depth + 1, trav.depths.get(v) ?? depth + 1);
    const baseSc = travSc * rec;

    factCandidates.push({
      kind: "graph",
      id: eid ? `${eid}#${rev}` : `${u}->${v}#${rev}`,
      text,
      score: baseSc,
      tokens: estimateTokens(text),
      metadata: {
        edge_id: eid,
        revision: rev,
        from_entity: u,
        to_entity: v,
        type: edgeType(edge),
        is_current: edge.is_current ?? true,
        valid_from: edge.valid_from ?? edge.event_time ?? null,
        valid_to: edge.valid_to ?? null,
      },
      ...(explain
        ? {
            score_parts: {
              seed_score: seedSc,
              traversal_score: travSc,
              rerank_score: 0,
              recency_factor: rec,
              diversity_penalty: 0,
              total_score: baseSc,
              seed_method: seeds,
              hop_distance: hop,
              hub_skipped: skippedSet.has(u) || skippedSet.has(v),
            },
          }
        : {}),
    });
  }

  const allCandidates = [...passageCandidates, ...factCandidates];
  if (rerank === "lexical" && allCandidates.length > 0) {
    const rrVals = bm25Scores(
      effectiveQueryTokens,
      allCandidates.map((item) => tokenize(item.text)),
    );
    const updated = allCandidates.map((item, idx) => {
      const rr = rrVals[idx] ?? 0;
      const rec = item.score_parts?.recency_factor ?? 1;
      const newScore = rec === 1 ? item.score + rr : item.score + rr * rec;
      return {
        ...item,
        score: newScore,
        ...(item.score_parts
          ? {
              score_parts: {
                ...item.score_parts,
                rerank_score: rr,
                total_score: newScore,
              },
            }
          : {}),
      };
    });
    passageCandidates = updated.filter((i) => i.kind === "source");
    factCandidates = updated.filter((i) => i.kind === "graph");
  } else if (rerank === "embeddings" && queryEmbedding && allCandidates.length > 0) {
    const updated = allCandidates.map((item) => {
      const vec =
        item.kind === "source" ? nodeEmbeddings?.get(item.id) : edgeEmbeddings?.get(item.id);
      const rr = vec ? Math.max(0, cosineSimilarity(queryEmbedding, vec)) : 0;
      const rec = item.score_parts?.recency_factor ?? 1;
      const newScore = item.score + rr * rec;
      return {
        ...item,
        score: newScore,
        ...(item.score_parts
          ? {
              score_parts: {
                ...item.score_parts,
                rerank_score: rr,
                total_score: newScore,
              },
            }
          : {}),
      };
    });
    passageCandidates = updated.filter((i) => i.kind === "source");
    factCandidates = updated.filter((i) => i.kind === "graph");
  }

  const byScoreThenId = (a: RetrievalItem, b: RetrievalItem): number => {
    const diff = b.score - a.score;
    return diff !== 0 ? diff : cmpStr(a.id, b.id);
  };
  passageCandidates.sort(byScoreThenId);
  factCandidates.sort(byScoreThenId);

  if (diversity > 0) {
    passageCandidates = applyDiversity(passageCandidates, diversity);
    factCandidates = applyDiversity(factCandidates, diversity);
  }

  if (maxPassages !== null) {
    passageCandidates = passageCandidates.slice(0, Math.max(0, maxPassages));
  }

  const ordered = [...passageCandidates, ...factCandidates];
  const packed: RetrievalItem[] = [];
  let usedTokens = 0;
  for (const item of ordered) {
    if (budgetTokens !== null && usedTokens + item.tokens > budgetTokens) continue;
    packed.push(item);
    usedTokens += item.tokens;
  }

  const finalItems = [
    ...packed.filter((i) => i.kind === "source"),
    ...packed.filter((i) => i.kind === "graph"),
  ];

  const context = formatContext(finalItems, numbered, numberPassagesOnly);
  const result: RetrievalResult = {
    query,
    items: finalItems,
    context,
    total_tokens: usedTokens,
    budget_tokens: budgetTokens,
    tiers: { seeds, traversal, rerank },
    skipped_hubs: trav.skippedHubs,
  };

  if (includeSubgraph) {
    result.subgraph = {
      nodes: Array.from(reachableSet)
        .sort(cmpStr)
        .flatMap((nid) => {
          const node = nodeMap.get(nid);
          return node ? [node] : [];
        }),
      edges: visibleEdges.filter(
        (e) => reachableSet.has(edgeFrom(e)) && reachableSet.has(edgeTo(e)),
      ),
    };
  }

  return result;
}

export function retrieveFromData(
  query: string,
  nodes: GraphNode[],
  edges: GraphEdge[],
  opts: RetrieveOptions = {},
): RetrievalResult {
  if (opts.seeds === "tigervector") {
    throw new ValidationError(
      "seeds='tigervector' requires a GraphStore implementing vectorSearch(); use retrieve().",
      { field: "seeds" },
    );
  }
  const needsEmb = opts.seeds === "embeddings" || opts.rerank === "embeddings";
  if (needsEmb && !opts.embedder) {
    throw new Error(`embedder is required when seeds=${opts.seeds} or rerank=${opts.rerank}`);
  }

  let queryVec: number[] | null = null;
  let nodeVecs: Map<string, number[]> | null = null;
  let edgeVecs: Map<string, number[]> | null = null;

  if (needsEmb && opts.embedder) {
    const nodeMap = new Map<string, GraphNode>();
    for (const n of nodes) {
      const nid = extractNodeId(n);
      if (nid) nodeMap.set(nid, n);
    }
    const nodeIds = Array.from(nodeMap.keys()).sort(cmpStr);
    const nodeTexts = nodeIds.flatMap((nid) => {
      const node = nodeMap.get(nid);
      return node ? [extractNodeText(node)] : [];
    });
    const edgeKeys = edges.map((e) => `${edgeId(e)}#${Number(e.revision ?? 1)}`);
    const edgeTexts = edges.map((e) => edgeText(e, nodeMap));
    const vectors = opts.embedder.embed([query, ...nodeTexts, ...edgeTexts]);
    if (vectors instanceof Promise) {
      throw new Error("Async embedder passed to sync retrieveFromData; use retrieve()");
    }
    queryVec = vectors[0] ?? null;
    nodeVecs = new Map();
    for (let i = 0; i < nodeIds.length; i++) {
      const nid = nodeIds[i];
      const vec = vectors[1 + i];
      if (nid !== undefined && vec !== undefined) nodeVecs.set(nid, vec);
    }
    edgeVecs = new Map();
    for (let i = 0; i < edgeKeys.length; i++) {
      const key = edgeKeys[i];
      const vec = vectors[1 + nodeIds.length + i];
      if (key !== undefined && vec !== undefined) edgeVecs.set(key, vec);
    }
  }

  return buildRetrieval(query, nodes, edges, opts, queryVec, nodeVecs, edgeVecs);
}

function flattenRecord<T extends Record<string, unknown>>(rec: T): T {
  const out: Record<string, unknown> = { ...rec };
  const props = out.properties;
  if (props && typeof props === "object" && !Array.isArray(props)) {
    for (const [k, v] of Object.entries(props as Record<string, unknown>)) {
      if (!(k in out)) {
        out[k] = v;
      }
    }
  }
  return out as T;
}

export async function loadGraphFromStore(
  store: GraphStoreLike,
  ns: string,
): Promise<{ nodes: GraphNode[]; edges: GraphEdge[] }> {
  const nodes = store.matchNodes
    ? await store.matchNodes(ns, {})
    : store.match_nodes
      ? await store.match_nodes(ns, null)
      : [];
  const edges = store.matchEdges
    ? await store.matchEdges(ns, { currentOnly: false })
    : store.match_edges
      ? await store.match_edges(ns, { current_only: false })
      : [];
  return {
    nodes: nodes.map((n) => flattenRecord(n as Record<string, unknown>) as GraphNode),
    edges: edges.map((e) => flattenRecord(e as Record<string, unknown>) as GraphEdge),
  };
}

export async function retrieve(
  store: GraphStoreLike,
  ns: string,
  query: string,
  opts: RetrieveOptions = {},
): Promise<RetrievalResult> {
  const { nodes, edges } = await loadGraphFromStore(store, ns);
  let seedScoresOverride: Map<string, number> | null = null;
  let queryVec: number[] | null = null;
  let nodeVecs: Map<string, number[]> | null = null;
  let edgeVecs: Map<string, number[]> | null = null;

  if (opts.seeds === "tigervector") {
    if (typeof store.vectorSearch !== "function") {
      throw new ValidationError("Store does not support TigerVector vectorSearch().", {
        field: "seeds",
      });
    }
    if (!opts.embedder) {
      throw new ValidationError("embedder is required when seeds='tigervector'.", {
        field: "embedder",
      });
    }
    const qVectors = await opts.embedder.embed([query]);
    const qVec = qVectors[0] ?? [];
    queryVec = qVec;
    const tvRows = await store.vectorSearch(ns, qVec, {
      topK: opts.maxNodes ?? 100,
      expandDepth: opts.depth ?? 2,
      maxNeighbors: opts.maxNodes ?? 100,
      currentOnly: !(opts.includeInvalidated ?? false),
      ...(opts.relationTypes ? { edgeTypes: [...opts.relationTypes] } : {}),
    });
    seedScoresOverride = new Map();
    for (const row of tvRows ?? []) {
      const rnid = String(row.node_id ?? row.id ?? "");
      if (rnid) seedScoresOverride.set(rnid, Number(row.score ?? 0));
    }
  }

  const needsEmb = opts.seeds === "embeddings" || opts.rerank === "embeddings";
  if (needsEmb && !opts.embedder) {
    throw new Error(`embedder is required when seeds=${opts.seeds} or rerank=${opts.rerank}`);
  }

  if (needsEmb && opts.embedder) {
    const nodeMap = new Map<string, GraphNode>();
    for (const n of nodes) {
      const nid = extractNodeId(n);
      if (nid) nodeMap.set(nid, n);
    }
    const nodeIds = Array.from(nodeMap.keys()).sort(cmpStr);
    const nodeTexts = nodeIds.flatMap((nid) => {
      const node = nodeMap.get(nid);
      return node ? [extractNodeText(node)] : [];
    });
    const edgeKeys = edges.map((e) => `${edgeId(e)}#${Number(e.revision ?? 1)}`);
    const edgeTexts = edges.map((e) => edgeText(e, nodeMap));
    const vectors = await opts.embedder.embed([query, ...nodeTexts, ...edgeTexts]);
    queryVec = vectors[0] ?? null;
    nodeVecs = new Map();
    for (let i = 0; i < nodeIds.length; i++) {
      const nid = nodeIds[i];
      const vec = vectors[1 + i];
      if (nid !== undefined && vec !== undefined) nodeVecs.set(nid, vec);
    }
    edgeVecs = new Map();
    for (let i = 0; i < edgeKeys.length; i++) {
      const key = edgeKeys[i];
      const vec = vectors[1 + nodeIds.length + i];
      if (key !== undefined && vec !== undefined) edgeVecs.set(key, vec);
    }
  }

  return buildRetrieval(
    query,
    nodes,
    edges,
    opts,
    queryVec,
    nodeVecs,
    edgeVecs,
    seedScoresOverride,
  );
}

export function searchFromData(
  query: string,
  nodes: GraphNode[],
  opts: {
    kind?: "all" | "entities" | "passages";
    types?: string[];
    limit?: number;
    synonyms?: Record<string, string[]>;
  } = {},
): SearchHit[] {
  const kind = opts.kind ?? "all";
  const limit = opts.limit ?? 20;
  const allowedTypes = opts.types ? new Set(opts.types.map((t) => t.toLowerCase())) : null;

  const candidates = nodes
    .filter((node) => {
      const isPassage = isPassageNode(node);
      if (kind === "entities" && isPassage) return false;
      if (kind === "passages" && !isPassage) return false;
      if (allowedTypes && !allowedTypes.has(extractNodeType(node).toLowerCase())) return false;
      return true;
    })
    .sort((a, b) => cmpStr(extractNodeId(a), extractNodeId(b)));

  const qTokens = opts.synonyms
    ? expandQuerySynonyms(tokenize(query), opts.synonyms)
    : tokenize(query);
  const docsTokens = candidates.map((n) => tokenize(extractNodeText(n)));
  const scores = bm25Scores(qTokens, docsTokens);

  const hits: SearchHit[] = [];
  for (let i = 0; i < candidates.length; i++) {
    const score = scores[i] ?? 0;
    if (score <= 0) continue;
    const node = candidates[i];
    if (!node) continue;
    const meta: Record<string, unknown> = {};
    for (const [k, v] of Object.entries(node)) {
      if (
        k !== "properties" &&
        (typeof v === "string" || typeof v === "number" || typeof v === "boolean" || v === null)
      ) {
        meta[k] = v;
      }
    }
    hits.push({
      id: extractNodeId(node),
      kind: isPassageNode(node) ? "passage" : "entity",
      type: extractNodeType(node),
      text: extractNodeText(node),
      score: round6(score),
      metadata: meta,
    });
  }
  hits.sort((a, b) => (b.score !== a.score ? b.score - a.score : cmpStr(a.id, b.id)));
  return hits.slice(0, Math.max(0, limit));
}

export function neighborsFromData(
  entityId: string,
  edges: GraphEdge[],
  opts: {
    direction?: Direction;
    limit?: number;
    relationTypes?: string[];
    asOf?: TimestampInput;
    knownAt?: TimestampInput;
    includeInvalidated?: boolean;
  } = {},
): NeighborEntry[] {
  const direction = opts.direction ?? "both";
  if (!(VALID_DIRECTIONS as readonly string[]).includes(direction)) {
    throw new Error(`Invalid direction: ${direction}`);
  }
  const asOfMs = parseTimestampMs(opts.asOf);
  const knownAtMs = parseTimestampMs(opts.knownAt);
  const visible = dedupeCurrentEdges(
    edges.filter((e) =>
      isEdgeVisible(e, {
        asOfMs,
        knownAtMs,
        includeInvalidated: opts.includeInvalidated ?? false,
        relationTypes: opts.relationTypes,
      }),
    ),
    asOfMs,
    knownAtMs,
  );

  const entries: NeighborEntry[] = [];
  for (const edge of visible) {
    const u = edgeFrom(edge);
    const v = edgeTo(edge);
    if ((direction === "both" || direction === "out") && u === entityId) {
      entries.push({
        entity_id: v,
        direction: "out",
        relation_id: edgeId(edge),
        relation_type: edgeType(edge),
        revision: Number(edge.revision ?? 1),
        edge: { ...edge },
      });
    }
    if (
      (direction === "both" || direction === "in") &&
      v === entityId &&
      (u !== v || direction === "in")
    ) {
      entries.push({
        entity_id: u,
        direction: "in",
        relation_id: edgeId(edge),
        relation_type: edgeType(edge),
        revision: Number(edge.revision ?? 1),
        edge: { ...edge },
      });
    }
  }
  entries.sort((a, b) => {
    const c1 = cmpStr(a.entity_id, b.entity_id);
    if (c1 !== 0) return c1;
    const c2 = cmpStr(a.relation_type, b.relation_type);
    if (c2 !== 0) return c2;
    const c3 = cmpStr(a.relation_id, b.relation_id);
    return c3 !== 0 ? c3 : a.revision - b.revision;
  });
  return entries.slice(0, Math.max(0, opts.limit ?? 50));
}

export function shortestPathFromData(
  fromId: string,
  toId: string,
  edges: GraphEdge[],
  opts: {
    maxDepth?: number;
    relationTypes?: string[];
    asOf?: TimestampInput;
    knownAt?: TimestampInput;
    includeInvalidated?: boolean;
  } = {},
): PathResult {
  if (fromId === toId) {
    return { from_id: fromId, to_id: toId, found: true, nodes: [fromId], edges: [], hops: 0 };
  }
  const maxDepth = opts.maxDepth ?? 6;
  const asOfMs = parseTimestampMs(opts.asOf);
  const knownAtMs = parseTimestampMs(opts.knownAt);
  const visible = dedupeCurrentEdges(
    edges.filter((e) =>
      isEdgeVisible(e, {
        asOfMs,
        knownAtMs,
        includeInvalidated: opts.includeInvalidated ?? false,
        relationTypes: opts.relationTypes,
      }),
    ),
    asOfMs,
    knownAtMs,
  );
  const adj = buildAdjacency(visible);

  const visited = new Set<string>([fromId]);
  const queue: Array<{ curr: string; nodes: string[]; edges: GraphEdge[] }> = [
    { curr: fromId, nodes: [fromId], edges: [] },
  ];
  let head = 0;
  while (head < queue.length) {
    const item = queue[head++];
    if (!item) break;
    if (item.edges.length >= maxDepth) continue;
    for (const [nxt, edge] of adj.get(item.curr) ?? []) {
      if (visited.has(nxt)) continue;
      const newNodes = [...item.nodes, nxt];
      const newEdges = [...item.edges, { ...edge }];
      if (nxt === toId) {
        return {
          from_id: fromId,
          to_id: toId,
          found: true,
          nodes: newNodes,
          edges: newEdges,
          hops: newEdges.length,
        };
      }
      visited.add(nxt);
      queue.push({ curr: nxt, nodes: newNodes, edges: newEdges });
    }
  }
  return { from_id: fromId, to_id: toId, found: false, nodes: [], edges: [], hops: -1 };
}
