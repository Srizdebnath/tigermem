/**
 * Optional SCIP (Source Code Intelligence Protocol) index loader for TypeScript SDK.
 *
 * Supports native SCIP JSON indexes with zero dependencies.
 * Binary protobuf `.scip` indexes require optional `protobufjs` / generated bindings
 * and throw a clear `missing_package` CodeParseError when absent.
 */

import { readFile } from "node:fs/promises";
import path from "node:path";
import { type CodeEdge, type CodeFileIndex, CodeParseError, type CodeSymbol } from "./parser.js";

const ROLE_DEFINITION = 0x1;
const ROLE_IMPORT = 0x2;
const ROLE_TEST = 0x20;

export interface ScipIndexData {
  toolName: string;
  toolVersion: string;
  projectRoot: string;
  files: Map<string, CodeFileIndex>;
  symbolCount: number;
  edgeCount: number;
}

interface RawScipOccurrence {
  symbol?: string;
  range?: number[];
  symbol_roles?: number;
  symbolRoles?: number;
}

interface RawScipSymbolInfo {
  symbol?: string;
  kind?: string | number;
  relationships?: Array<{
    symbol?: string;
    is_implementation?: boolean;
    isImplementation?: boolean;
  }>;
}

interface RawScipDocument {
  relative_path?: string;
  relativePath?: string;
  language?: string;
  symbols?: RawScipSymbolInfo[];
  occurrences?: RawScipOccurrence[];
}

export interface RawScipIndex {
  metadata?: {
    tool_info?: { name?: string; version?: string };
    toolInfo?: { name?: string; version?: string };
    project_root?: string;
    projectRoot?: string;
  };
  documents?: RawScipDocument[];
}

function shortSymbolName(scipSymbol: string): string {
  if (!scipSymbol) return "";
  if (scipSymbol.startsWith("local ")) return scipSymbol.replaceAll(" ", "_");
  let tail =
    scipSymbol
      .replace(/[().]+$/, "")
      .split("/")
      .pop() ?? scipSymbol;
  for (const sep of ["#", "."]) {
    if (tail.includes(sep)) {
      const parts = tail.split(sep).filter(Boolean);
      const last = parts[parts.length - 1];
      if (last !== undefined) tail = last;
    }
  }
  return tail.replace(/\(\)$/, "") || scipSymbol;
}

function symbolKindFromScip(
  rawKind: string | number | undefined,
  name: string,
): CodeSymbol["kind"] {
  if (typeof rawKind === "string") {
    const lower = rawKind.toLowerCase();
    if (lower.includes("class") || lower.includes("struct")) return "class";
    if (lower.includes("interface") || lower.includes("trait")) return "interface";
    if (lower.includes("method")) return "method";
    if (lower.includes("type")) return "type";
    if (lower.includes("function")) return "function";
  } else if (typeof rawKind === "number") {
    if (rawKind === 7 || rawKind === 49) return "class";
    if (rawKind === 21 || rawKind === 53) return "interface";
    if (rawKind === 26 || rawKind === 9) return "method";
    if (rawKind === 17 || rawKind === 66) return "function";
  }
  return name[0] && name[0] === name[0].toUpperCase() ? "class" : "function";
}

export function loadScipObject(data: RawScipIndex): ScipIndexData {
  const meta = data.metadata ?? {};
  const toolInfo = meta.tool_info ?? meta.toolInfo ?? {};
  const files = new Map<string, CodeFileIndex>();
  const defOwners = new Map<string, string>();
  let symbolCount = 0;
  let edgeCount = 0;

  const docs = data.documents ?? [];
  for (const doc of docs) {
    const relPath = (doc.relative_path ?? doc.relativePath ?? "").replaceAll("\\", "/");
    if (!relPath) continue;
    const language = (doc.language ?? "unknown").toLowerCase();
    const fidx: CodeFileIndex = {
      filePath: relPath,
      language,
      parser: "scip",
      symbols: [],
      edges: [],
      imports: [],
      endpoints: [],
      isTestFile: false,
    };
    files.set(relPath, fidx);

    const infoMap = new Map<string, RawScipSymbolInfo>();
    for (const info of doc.symbols ?? []) {
      if (info.symbol) infoMap.set(info.symbol, info);
    }

    const seen = new Set<string>();
    for (const occ of doc.occurrences ?? []) {
      const scipSym = occ.symbol ?? "";
      if (!scipSym) continue;
      const roles = occ.symbol_roles ?? occ.symbolRoles ?? 0;
      if ((roles & ROLE_DEFINITION) !== 0) {
        const line = occ.range && occ.range.length > 0 ? (occ.range[0] ?? 0) + 1 : 1;
        const short = shortSymbolName(scipSym);
        const symId = `sym:${relPath}::${short}`;
        defOwners.set(scipSym, symId);
        if (!seen.has(symId)) {
          seen.add(symId);
          fidx.symbols.push({
            symbolId: symId,
            name: short,
            kind: symbolKindFromScip(infoMap.get(scipSym)?.kind, short),
            filePath: relPath,
            line,
            endLine: line,
            isTest: (roles & ROLE_TEST) !== 0,
            isExported: true,
            language,
          });
          symbolCount += 1;
        }
      }
    }
  }

  for (const doc of docs) {
    const relPath = (doc.relative_path ?? doc.relativePath ?? "").replaceAll("\\", "/");
    const fidx = files.get(relPath);
    if (!fidx) continue;
    const fileNodeId = `file:${relPath}`;

    for (const info of doc.symbols ?? []) {
      const srcId = (info.symbol && defOwners.get(info.symbol)) || fileNodeId;
      for (const rel of info.relationships ?? []) {
        if (!rel.symbol) continue;
        const relToId = defOwners.get(rel.symbol);
        const edge: CodeEdge = {
          fromId: srcId,
          edgeType: rel.is_implementation || rel.isImplementation ? "EXTENDS" : "REFERENCES",
          toName: shortSymbolName(rel.symbol),
          ...(relToId !== undefined ? { toId: relToId } : {}),
          filePath: relPath,
          line: 1,
        };
        fidx.edges.push(edge);
        edgeCount += 1;
      }
    }

    for (const occ of doc.occurrences ?? []) {
      const scipSym = occ.symbol ?? "";
      if (!scipSym) continue;
      const roles = occ.symbol_roles ?? occ.symbolRoles ?? 0;
      if ((roles & ROLE_DEFINITION) !== 0) continue;
      const line = occ.range && occ.range.length > 0 ? (occ.range[0] ?? 0) + 1 : 1;
      const short = shortSymbolName(scipSym);
      const isImport = (roles & ROLE_IMPORT) !== 0;
      if (isImport) fidx.imports.push(short);
      const occToId = defOwners.get(scipSym);
      fidx.edges.push({
        fromId: fileNodeId,
        edgeType: isImport ? "IMPORTS" : "REFERENCES",
        toName: short,
        ...(occToId !== undefined ? { toId: occToId } : {}),
        filePath: relPath,
        line,
      });
      edgeCount += 1;
    }

    fidx.imports = Array.from(new Set(fidx.imports)).sort();
  }

  return {
    toolName: toolInfo.name ?? "",
    toolVersion: toolInfo.version ?? "",
    projectRoot: meta.project_root ?? meta.projectRoot ?? "",
    files,
    symbolCount,
    edgeCount,
  };
}

export async function loadScipJson(filePath: string): Promise<ScipIndexData> {
  const raw = JSON.parse(await readFile(filePath, "utf8")) as unknown;
  if (!raw || typeof raw !== "object" || Array.isArray(raw)) {
    throw new CodeParseError("SCIP JSON index must be a JSON object.", {
      code: "invalid_scip_index",
      hint: "Expected a SCIP JSON object containing 'metadata' and 'documents'.",
    });
  }
  return loadScipObject(raw as RawScipIndex);
}

export async function loadScipProtobuf(filePath: string): Promise<ScipIndexData> {
  void filePath;
  throw new CodeParseError(
    "Optional protobuf SCIP bindings are required to load binary .scip indexes.",
    {
      code: "missing_package",
      hint: "Install protobufjs with generated SCIP bindings, or export the SCIP index as JSON and call loadScipJson().",
    },
  );
}

export async function loadScipIndex(filePath: string): Promise<ScipIndexData> {
  if (path.extname(filePath).toLowerCase() === ".json") {
    return loadScipJson(filePath);
  }
  return loadScipProtobuf(filePath);
}
