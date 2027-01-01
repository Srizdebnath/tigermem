/**
 * Code graph indexing, impact analysis, unused symbol detection, endpoint listing,
 * and historical git commit snapshots for TigerMem TypeScript SDK.
 */

import { execFile } from "node:child_process";
import { readFile, readdir, realpath, stat } from "node:fs/promises";
import path from "node:path";
import { promisify } from "node:util";
import {
  DEFAULT_EXCLUDES,
  PathContainmentError,
  matchesAnyGlob,
  resolveWithinWorkspace,
} from "../sync.js";
import {
  type CodeEdge,
  type CodeEndpoint,
  type CodeFileIndex,
  CodeParseError,
  type CodeSymbol,
  detectLanguage,
  parseFile,
} from "./parser.js";

const execFileAsync = promisify(execFile);

export const IMPACT_EDGE_TYPES = new Set([
  "CALLS",
  "IMPORTS",
  "CONSTRUCTS",
  "REFERENCES",
  "EXTENDS",
  "IMPLEMENTS",
  "EXPOSES",
  "TESTS",
]);

export interface ImpactItem {
  symbolId: string;
  name: string;
  kind: string;
  filePath: string;
  depth: number;
  viaEdgeType: string;
  viaFrom: string;
}

export interface ImpactResult {
  rootId: string;
  direction: "upstream" | "downstream" | "both";
  maxDepth: number;
  engine: "gsql" | "sdk";
  impacted: ImpactItem[];
  fallbackReason?: string;
}

export interface CodeGraph {
  root: string;
  commit?: string;
  files: Map<string, CodeFileIndex>;
  symbols: Map<string, CodeSymbol>;
  edges: CodeEdge[];
  endpoints: CodeEndpoint[];
  skippedFiles: string[];
  errors: Array<{ path: string; code: string; error: string }>;
  outAdj: Map<string, Array<{ target: string; edgeType: string }>>;
  inAdj: Map<string, Array<{ source: string; edgeType: string }>>;
  nameToIds: Map<string, string[]>;
}

function rebuildIndexes(graph: CodeGraph): void {
  graph.symbols.clear();
  graph.edges = [];
  graph.endpoints = [];
  graph.nameToIds.clear();
  graph.outAdj.clear();
  graph.inAdj.clear();

  for (const fidx of graph.files.values()) {
    for (const sym of fidx.symbols) {
      graph.symbols.set(sym.symbolId, sym);
      const list = graph.nameToIds.get(sym.name) ?? [];
      list.push(sym.symbolId);
      graph.nameToIds.set(sym.name, list);
    }
    graph.endpoints.push(...fidx.endpoints);
  }

  for (const fidx of graph.files.values()) {
    const localByName = new Map(fidx.symbols.map((s) => [s.name, s.symbolId]));
    for (const edge of fidx.edges) {
      let targetId = edge.toId;
      if (!targetId) {
        const leaf = edge.toName.split(".").pop() ?? edge.toName;
        targetId = localByName.get(edge.toName) ?? localByName.get(leaf);
        if (!targetId) {
          const candidates = graph.nameToIds.get(leaf);
          if (candidates && candidates.length > 0) {
            targetId = [...candidates].sort()[0];
          }
        }
      }
      const resolved: CodeEdge =
        targetId === undefined || targetId === edge.toId ? edge : { ...edge, toId: targetId };
      graph.edges.push(resolved);
      if (targetId) {
        const outList = graph.outAdj.get(resolved.fromId) ?? [];
        outList.push({ target: targetId, edgeType: resolved.edgeType });
        graph.outAdj.set(resolved.fromId, outList);

        const inList = graph.inAdj.get(targetId) ?? [];
        inList.push({ source: resolved.fromId, edgeType: resolved.edgeType });
        graph.inAdj.set(targetId, inList);
      }
    }
  }
}

function createEmptyGraph(root: string, commit?: string): CodeGraph {
  return {
    root,
    ...(commit !== undefined ? { commit } : {}),
    files: new Map(),
    symbols: new Map(),
    edges: [],
    endpoints: [],
    skippedFiles: [],
    errors: [],
    outAdj: new Map(),
    inAdj: new Map(),
    nameToIds: new Map(),
  };
}

function resolveSymbolId(graph: CodeGraph, identifier: string): string {
  if (
    graph.symbols.has(identifier) ||
    identifier.startsWith("endpoint:") ||
    identifier.startsWith("file:")
  ) {
    return identifier;
  }
  const matches = graph.nameToIds.get(identifier);
  if (matches && matches.length > 0) return [...matches].sort()[0] ?? identifier;
  return identifier;
}

export interface IndexCodeOptions {
  excludeGlobs?: readonly string[];
  workspaceRoot?: string;
  languages?: readonly string[];
  skipUnavailableParsers?: boolean;
}

async function walkCode(
  root: string,
  wsRoot: string,
  dir: string,
  excludeGlobs: readonly string[],
  allowedLangs: Set<string> | undefined,
  skipUnavailable: boolean,
  graph: CodeGraph,
): Promise<void> {
  const entries = await readdir(dir, { withFileTypes: true });
  entries.sort((a, b) => a.name.localeCompare(b.name));

  for (const entry of entries) {
    const full = path.join(dir, entry.name);
    const relPosix = path.relative(root, full).split(path.sep).join("/");
    if (entry.isDirectory()) {
      if (matchesAnyGlob(relPosix, excludeGlobs)) continue;
      await walkCode(root, wsRoot, full, excludeGlobs, allowedLangs, skipUnavailable, graph);
      continue;
    }
    if (matchesAnyGlob(relPosix, excludeGlobs)) continue;
    const spec = detectLanguage(full);
    if (!spec) continue;
    if (allowedLangs && !allowedLangs.has(spec.name)) continue;

    let resolved: string;
    try {
      resolved = await resolveWithinWorkspace(full, wsRoot, "file");
    } catch (err) {
      if (err instanceof PathContainmentError) {
        graph.skippedFiles.push(relPosix);
        continue;
      }
      throw err;
    }
    const st = await stat(resolved);
    if (!st.isFile()) continue;

    const source = await readFile(resolved, "utf8");
    try {
      const fidx = parseFile(resolved, source, { relPath: relPosix, language: spec.name });
      graph.files.set(relPosix, fidx);
    } catch (err) {
      if (err instanceof CodeParseError) {
        if (err.code === "missing_package" && skipUnavailable) {
          graph.skippedFiles.push(relPosix);
          continue;
        }
        graph.errors.push({ path: relPosix, code: err.code, error: err.message });
        continue;
      }
      throw err;
    }
  }
}

export async function indexCode(
  rootDir: string,
  options: IndexCodeOptions = {},
): Promise<CodeGraph> {
  const target = options.workspaceRoot
    ? await resolveWithinWorkspace(rootDir, options.workspaceRoot, "root")
    : await realpath(rootDir);
  const wsRoot = options.workspaceRoot ? await realpath(options.workspaceRoot) : target;
  const excludeGlobs = options.excludeGlobs ?? DEFAULT_EXCLUDES;
  const allowedLangs = options.languages
    ? new Set(options.languages.map((l) => l.toLowerCase()))
    : undefined;
  const graph = createEmptyGraph(target);
  await walkCode(
    target,
    wsRoot,
    target,
    excludeGlobs,
    allowedLangs,
    options.skipUnavailableParsers ?? true,
    graph,
  );
  rebuildIndexes(graph);
  return graph;
}

export interface CodeImpactOptions {
  direction?: "upstream" | "downstream" | "both";
  maxDepth?: number;
  maxNodes?: number;
  edgeTypes?: readonly string[];
  gsqlRunner?: (
    queryName: string,
    params: Record<string, unknown>,
  ) =>
    | Promise<{ impacted?: Array<Record<string, unknown>> }>
    | { impacted?: Array<Record<string, unknown>> };
  ns?: string;
}

export async function codeImpact(
  graph: CodeGraph,
  symbol: string,
  options: CodeImpactOptions = {},
): Promise<ImpactResult> {
  const direction = options.direction ?? "downstream";
  const maxDepth = options.maxDepth ?? 4;
  const maxNodes = options.maxNodes ?? 500;
  const allowedEdges = options.edgeTypes
    ? new Set(options.edgeTypes.map((e) => e.toUpperCase()))
    : IMPACT_EDGE_TYPES;
  const rootId = resolveSymbolId(graph, symbol);

  let fallbackReason: string | undefined;
  if (options.gsqlRunner) {
    try {
      const payload = await options.gsqlRunner("tm_impact", {
        ns_val: options.ns ?? "default",
        root_id: rootId,
        direction,
        max_depth: maxDepth,
        max_nodes: maxNodes,
        edge_types: Array.from(allowedEdges).sort(),
      });
      if (payload && Array.isArray(payload.impacted)) {
        const impacted: ImpactItem[] = payload.impacted.map((entry) => {
          const nid = String(entry.node_id ?? "");
          const sym = graph.symbols.get(nid);
          return {
            symbolId: nid,
            name: sym?.name ?? nid,
            kind: sym?.kind ?? String(entry.label ?? "unknown"),
            filePath: sym?.filePath ?? "",
            depth: Number(entry.depth ?? 0),
            viaEdgeType: String(entry.via_edge_type ?? ""),
            viaFrom: String(entry.via_from ?? ""),
          };
        });
        return { rootId, direction, maxDepth, engine: "gsql", impacted };
      }
    } catch (err) {
      fallbackReason = err instanceof Error ? err.message : String(err);
    }
  }

  const visited = new Set<string>([rootId]);
  const queue: Array<{ id: string; depth: number }> = [{ id: rootId, depth: 0 }];
  const impacted: ImpactItem[] = [];

  while (queue.length > 0 && impacted.length < maxNodes) {
    const current = queue.shift();
    if (!current || current.depth >= maxDepth) continue;

    const neighbors: Array<{ id: string; edgeType: string }> = [];
    if (direction === "downstream" || direction === "both") {
      for (const n of graph.outAdj.get(current.id) ?? []) {
        neighbors.push({ id: n.target, edgeType: n.edgeType });
      }
    }
    if (direction === "upstream" || direction === "both") {
      for (const n of graph.inAdj.get(current.id) ?? []) {
        neighbors.push({ id: n.source, edgeType: n.edgeType });
      }
    }

    for (const n of neighbors) {
      if (!allowedEdges.has(n.edgeType) || visited.has(n.id)) continue;
      visited.add(n.id);
      const sym = graph.symbols.get(n.id);
      impacted.push({
        symbolId: n.id,
        name: sym?.name ?? n.id,
        kind: sym?.kind ?? (n.id.startsWith("endpoint:") ? "endpoint" : "file"),
        filePath: sym?.filePath ?? "",
        depth: current.depth + 1,
        viaEdgeType: n.edgeType,
        viaFrom: current.id,
      });
      if (impacted.length >= maxNodes) break;
      queue.push({ id: n.id, depth: current.depth + 1 });
    }
  }

  return {
    rootId,
    direction,
    maxDepth,
    engine: "sdk",
    impacted,
    ...(fallbackReason !== undefined ? { fallbackReason } : {}),
  };
}

export function codeUnused(
  graph: CodeGraph,
  options?: { includeTests?: boolean; includePrivate?: boolean; excludeNames?: readonly string[] },
): CodeSymbol[] {
  const includeTests = options?.includeTests ?? false;
  const includePrivate = options?.includePrivate ?? true;
  const excluded = new Set(options?.excludeNames ?? ["main", "__init__"]);
  const exposed = new Set(graph.endpoints.map((e) => e.handlerId));
  const referenced = new Set<string>();

  for (const edge of graph.edges) {
    if (
      edge.toId &&
      ["CALLS", "CONSTRUCTS", "REFERENCES", "EXTENDS", "IMPLEMENTS", "TESTS"].includes(
        edge.edgeType,
      )
    ) {
      referenced.add(edge.toId);
    }
  }

  return Array.from(graph.symbols.values())
    .filter((sym) => {
      if (!includeTests && sym.isTest) return false;
      if (!includePrivate && sym.name.startsWith("_")) return false;
      if (excluded.has(sym.name)) return false;
      if (exposed.has(sym.symbolId)) return false;
      if (referenced.has(sym.symbolId)) return false;
      return true;
    })
    .sort((a, b) => a.filePath.localeCompare(b.filePath) || a.line - b.line);
}

export function codeEndpoints(
  graph: CodeGraph,
  options?: { method?: string; pathPrefix?: string },
): CodeEndpoint[] {
  const methodFilter = options?.method?.toUpperCase();
  return graph.endpoints
    .filter((ep) => {
      if (methodFilter && !ep.method.toUpperCase().split(",").includes(methodFilter)) return false;
      if (options?.pathPrefix && !ep.path.startsWith(options.pathPrefix)) return false;
      return true;
    })
    .sort((a, b) => a.path.localeCompare(b.path) || a.method.localeCompare(b.method));
}

export async function atCommit(
  repoRoot: string,
  commit: string,
  options?: { excludeGlobs?: readonly string[]; skipUnavailableParsers?: boolean },
): Promise<CodeGraph> {
  const root = await realpath(repoRoot);
  const { stdout: shaRaw } = await execFileAsync("git", [
    "-C",
    root,
    "rev-parse",
    "--verify",
    `${commit}^{commit}`,
  ]);
  const sha = shaRaw.trim();
  const { stdout: treeRaw } = await execFileAsync("git", [
    "-C",
    root,
    "ls-tree",
    "-r",
    "--name-only",
    sha,
  ]);
  const excludeGlobs = options?.excludeGlobs ?? DEFAULT_EXCLUDES;
  const skipUnavailable = options?.skipUnavailableParsers ?? true;
  const graph = createEmptyGraph(root, sha);

  for (const relPosix of treeRaw
    .split(/\r?\n/)
    .map((l) => l.trim())
    .filter(Boolean)
    .sort()) {
    if (matchesAnyGlob(relPosix, excludeGlobs)) continue;
    const spec = detectLanguage(relPosix);
    if (!spec) continue;
    const { stdout: source } = await execFileAsync("git", [
      "-C",
      root,
      "show",
      `${sha}:${relPosix}`,
    ]);
    try {
      graph.files.set(
        relPosix,
        parseFile(relPosix, source, { relPath: relPosix, language: spec.name }),
      );
    } catch (err) {
      if (err instanceof CodeParseError && err.code === "missing_package" && skipUnavailable) {
        graph.skippedFiles.push(relPosix);
        continue;
      }
      throw err;
    }
  }

  rebuildIndexes(graph);
  return graph;
}
