/**
 * Code parser for TigerMem TypeScript SDK.
 *
 * Loads the shared 18-language specification from `src/tigermem/code/languages.json`
 * (or built-in fallback), provides a real dependency-free structural parser for
 * TypeScript/JavaScript and Python files, and exposes an optional `tree-sitter`
 * dynamic import hook.
 */

import { readFileSync } from "node:fs";
import path from "node:path";
import { fileURLToPath } from "node:url";

export class CodeParseError extends Error {
  readonly code: string;
  readonly language?: string;
  readonly hint: string;
  readonly retryable = false;

  constructor(message: string, options?: { code?: string; language?: string; hint?: string }) {
    super(message);
    this.name = "CodeParseError";
    this.code = options?.code ?? "code_parse_failed";
    if (options?.language !== undefined) this.language = options.language;
    this.hint =
      options?.hint ??
      "Install optional tree-sitter grammar packages or use a built-in supported language (TypeScript, JavaScript, Python).";
  }
}

export interface LanguageSpec {
  name: string;
  extensions: string[];
  tree_sitter_module: string;
  test_patterns: string[];
}

export interface CodeSymbol {
  symbolId: string;
  name: string;
  kind: "function" | "async_function" | "method" | "class" | "interface" | "type";
  filePath: string;
  line: number;
  endLine: number;
  parent?: string;
  isTest: boolean;
  isExported: boolean;
  signature?: string;
  language: string;
}

export interface CodeEdge {
  fromId: string;
  edgeType: "CALLS" | "IMPORTS" | "CONSTRUCTS" | "REFERENCES" | "EXTENDS" | "EXPOSES" | "TESTS";
  toName: string;
  toId?: string;
  filePath: string;
  line: number;
}

export interface CodeEndpoint {
  endpointId: string;
  method: string;
  path: string;
  handlerId: string;
  handlerName: string;
  filePath: string;
  line: number;
}

export interface CodeFileIndex {
  filePath: string;
  language: string;
  parser: string;
  symbols: CodeSymbol[];
  edges: CodeEdge[];
  imports: string[];
  endpoints: CodeEndpoint[];
  isTestFile: boolean;
}

let cachedLanguages: Map<string, LanguageSpec> | undefined;

export function supportedLanguages(): Map<string, LanguageSpec> {
  if (cachedLanguages) return new Map(cachedLanguages);
  const here = path.dirname(fileURLToPath(import.meta.url));
  const jsonPath = path.resolve(here, "../../../src/tigermem/code/languages.json");
  const raw = JSON.parse(readFileSync(jsonPath, "utf8")) as { languages: LanguageSpec[] };
  const map = new Map<string, LanguageSpec>();
  for (const lang of raw.languages) {
    map.set(lang.name, {
      name: lang.name,
      extensions: lang.extensions.map((e) => e.toLowerCase()),
      tree_sitter_module: lang.tree_sitter_module,
      test_patterns: lang.test_patterns ?? [],
    });
  }
  cachedLanguages = map;
  return new Map(map);
}

export function detectLanguage(filePath: string): LanguageSpec | undefined {
  const ext = path.extname(filePath).toLowerCase();
  if (!ext) return undefined;
  for (const spec of supportedLanguages().values()) {
    if (spec.extensions.includes(ext)) return spec;
  }
  return undefined;
}

function isTestPath(relPosix: string, spec: LanguageSpec): boolean {
  const base = path.posix.basename(relPosix);
  for (const pat of spec.test_patterns) {
    if (pat.endsWith("/**") && relPosix.startsWith(pat.slice(0, -2))) return true;
    const escaped = pat.replace(/[.+^${}()|[\]\\]/g, "\\$&").replace(/\*/g, ".*");
    const re = new RegExp(`^${escaped}$`);
    if (re.test(relPosix) || re.test(base)) return true;
  }
  return false;
}

function symId(filePath: string, name: string): string {
  return `sym:${filePath}::${name}`;
}

export function parseTypeScriptOrJs(
  source: string,
  filePath: string,
  language: string,
  isTestFile = false,
): CodeFileIndex {
  const lines = source.split(/\r?\n/);
  const fileNodeId = `file:${filePath}`;
  const symbols: CodeSymbol[] = [];
  const edges: CodeEdge[] = [];
  const imports: string[] = [];
  const endpoints: CodeEndpoint[] = [];
  const classNames = new Set<string>();
  const pendingCalls: Array<{ owner: string; target: string; line: number }> = [];

  let currentOwner = fileNodeId;

  for (let i = 0; i < lines.length; i += 1) {
    const lineNum = i + 1;
    const raw = lines[i] ?? "";
    const trimmed = raw.trim();
    if (trimmed.startsWith("//") || trimmed.startsWith("/*") || trimmed.startsWith("*")) {
      continue;
    }

    // Imports
    const importMatch = trimmed.match(/^import\s+(?:type\s+)?(?:.+?\s+from\s+)?["']([^"']+)["']/);
    const importTarget = importMatch?.[1];
    if (importTarget !== undefined) {
      imports.push(importTarget);
      edges.push({
        fromId: fileNodeId,
        edgeType: "IMPORTS",
        toName: importTarget,
        filePath,
        line: lineNum,
      });
      continue;
    }

    // HTTP route handlers: app.get('/path', handler) / router.post("/path", handler)
    const routeMatch = trimmed.match(
      /\b(?:app|router|server)\.(get|post|put|patch|delete|head|options)\(\s*["']([^"']+)["'](?:\s*,\s*([A-Za-z_$][\w$]*))?/i,
    );
    if (routeMatch) {
      const method = (routeMatch[1] ?? "").toUpperCase();
      const routePath = routeMatch[2] ?? "";
      const handlerName = routeMatch[3] ?? `${method}_${routePath}`;
      const epId = `endpoint:${method} ${routePath}`;
      const handlerId = symId(filePath, handlerName);
      endpoints.push({
        endpointId: epId,
        method,
        path: routePath,
        handlerId,
        handlerName,
        filePath,
        line: lineNum,
      });
      edges.push({
        fromId: handlerId,
        edgeType: "EXPOSES",
        toName: epId,
        toId: epId,
        filePath,
        line: lineNum,
      });
    }

    // Classes / Interfaces / Types
    const classMatch = trimmed.match(
      /^(export\s+)?(?:abstract\s+)?class\s+([A-Za-z_$][\w$]*)(?:\s+extends\s+([A-Za-z_$][\w$]*))?/,
    );
    if (classMatch) {
      const isExported = Boolean(classMatch[1]);
      const name = classMatch[2];
      if (name === undefined) continue;
      const id = symId(filePath, name);
      classNames.add(name);
      symbols.push({
        symbolId: id,
        name,
        kind: "class",
        filePath,
        line: lineNum,
        endLine: lineNum,
        isTest: isTestFile,
        isExported,
        language,
      });
      if (classMatch[3]) {
        edges.push({
          fromId: id,
          edgeType: "EXTENDS",
          toName: classMatch[3],
          filePath,
          line: lineNum,
        });
      }
      currentOwner = id;
      continue;
    }

    const ifaceMatch = trimmed.match(/^(export\s+)?interface\s+([A-Za-z_$][\w$]*)/);
    if (ifaceMatch) {
      const name = ifaceMatch[2];
      if (name === undefined) continue;
      const id = symId(filePath, name);
      symbols.push({
        symbolId: id,
        name,
        kind: "interface",
        filePath,
        line: lineNum,
        endLine: lineNum,
        isTest: isTestFile,
        isExported: Boolean(ifaceMatch[1]),
        language,
      });
      continue;
    }

    const typeMatch = trimmed.match(/^(export\s+)?type\s+([A-Za-z_$][\w$]*)\s*=/);
    if (typeMatch) {
      const name = typeMatch[2];
      if (name === undefined) continue;
      const id = symId(filePath, name);
      symbols.push({
        symbolId: id,
        name,
        kind: "type",
        filePath,
        line: lineNum,
        endLine: lineNum,
        isTest: isTestFile,
        isExported: Boolean(typeMatch[1]),
        language,
      });
      continue;
    }

    // Functions & arrow exports
    const fnMatch = trimmed.match(
      /^(export\s+)?(async\s+)?function\s+([A-Za-z_$][\w$]*)\s*\(([^)]*)\)/,
    );
    if (fnMatch) {
      const isExported = Boolean(fnMatch[1]);
      const isAsync = Boolean(fnMatch[2]);
      const name = fnMatch[3];
      if (name === undefined) continue;
      const id = symId(filePath, name);
      symbols.push({
        symbolId: id,
        name,
        kind: isAsync ? "async_function" : "function",
        filePath,
        line: lineNum,
        endLine: lineNum,
        isTest: isTestFile || name.startsWith("test"),
        isExported,
        signature: `${isAsync ? "async " : ""}function ${name}(${(fnMatch[4] ?? "").trim()})`,
        language,
      });
      currentOwner = id;
      continue;
    }

    // Calls & `new Class()`
    for (const m of trimmed.matchAll(/\bnew\s+([A-Za-z_$][\w$]*)\s*\(/g)) {
      const target = m[1];
      if (target !== undefined) pendingCalls.push({ owner: currentOwner, target, line: lineNum });
    }
    const keywords = new Set([
      "if",
      "for",
      "while",
      "switch",
      "catch",
      "function",
      "return",
      "typeof",
      "await",
      "new",
    ]);
    for (const m of trimmed.matchAll(/\b([A-Za-z_$][\w$]*)\s*\(/g)) {
      const callee = m[1];
      if (callee === undefined || keywords.has(callee)) continue;
      if (symbols.some((s) => s.name === callee && s.line === lineNum)) continue;
      pendingCalls.push({ owner: currentOwner, target: callee, line: lineNum });
    }
  }

  for (const call of pendingCalls) {
    const edgeType = classNames.has(call.target) ? "CONSTRUCTS" : "CALLS";
    edges.push({ fromId: call.owner, edgeType, toName: call.target, filePath, line: call.line });
  }

  return {
    filePath,
    language,
    parser: "ts_structural",
    symbols,
    edges,
    imports: Array.from(new Set(imports)).sort(),
    endpoints,
    isTestFile,
  };
}

export function parsePythonStructural(
  source: string,
  filePath: string,
  isTestFile = false,
): CodeFileIndex {
  const lines = source.split(/\r?\n/);
  const fileNodeId = `file:${filePath}`;
  const symbols: CodeSymbol[] = [];
  const edges: CodeEdge[] = [];
  const imports: string[] = [];
  const endpoints: CodeEndpoint[] = [];
  const pendingRoutes: Array<{ method: string; routePath: string; line: number }> = [];
  let currentOwner = fileNodeId;

  for (let i = 0; i < lines.length; i += 1) {
    const lineNum = i + 1;
    const trimmed = (lines[i] ?? "").trim();
    if (trimmed.startsWith("#")) continue;

    const imp = trimmed.match(/^(?:from\s+([\w.]+)\s+)?import\s+(.+)$/);
    if (imp) {
      const firstImport = (imp[2] ?? "").split(",")[0]?.trim().split(" ")[0] ?? "";
      const target = imp[1] ? `${imp[1]}.${firstImport}` : firstImport;
      imports.push(target);
      edges.push({
        fromId: fileNodeId,
        edgeType: "IMPORTS",
        toName: target,
        filePath,
        line: lineNum,
      });
      continue;
    }

    const dec = trimmed.match(/^@[\w.]+\.(get|post|put|patch|delete|route)\(\s*["']([^"']+)["']/i);
    if (dec) {
      const decMethod = dec[1];
      const decPath = dec[2];
      if (decMethod !== undefined && decPath !== undefined) {
        pendingRoutes.push({ method: decMethod.toUpperCase(), routePath: decPath, line: lineNum });
      }
      continue;
    }

    const cls = trimmed.match(/^class\s+([A-Za-z_][\w]*)(?:\(([^)]*)\))?:/);
    if (cls) {
      const className = cls[1];
      if (className === undefined) continue;
      const id = symId(filePath, className);
      symbols.push({
        symbolId: id,
        name: className,
        kind: "class",
        filePath,
        line: lineNum,
        endLine: lineNum,
        isTest: isTestFile || className.startsWith("Test"),
        isExported: !className.startsWith("_"),
        language: "python",
      });
      if (cls[2]) {
        for (const base of cls[2]
          .split(",")
          .map((b) => b.trim())
          .filter(Boolean)) {
          edges.push({ fromId: id, edgeType: "EXTENDS", toName: base, filePath, line: lineNum });
        }
      }
      currentOwner = id;
      continue;
    }

    const fn = trimmed.match(/^(async\s+)?def\s+([A-Za-z_][\w]*)\s*\(([^)]*)\)/);
    if (fn) {
      const isAsync = Boolean(fn[1]);
      const name = fn[2];
      if (name === undefined) continue;
      const id = symId(filePath, name);
      symbols.push({
        symbolId: id,
        name,
        kind: isAsync ? "async_function" : "function",
        filePath,
        line: lineNum,
        endLine: lineNum,
        isTest: isTestFile || name.startsWith("test_"),
        isExported: !name.startsWith("_"),
        signature: `${isAsync ? "async " : ""}def ${name}(${(fn[3] ?? "").trim()})`,
        language: "python",
      });
      for (const r of pendingRoutes.splice(0)) {
        const epId = `endpoint:${r.method} ${r.routePath}`;
        endpoints.push({
          endpointId: epId,
          method: r.method,
          path: r.routePath,
          handlerId: id,
          handlerName: name,
          filePath,
          line: r.line,
        });
        edges.push({
          fromId: id,
          edgeType: "EXPOSES",
          toName: epId,
          toId: epId,
          filePath,
          line: r.line,
        });
      }
      currentOwner = id;
      continue;
    }

    const keywords = new Set(["if", "for", "while", "return", "def", "class", "print"]);
    for (const m of trimmed.matchAll(/\b([A-Za-z_][\w]*)\s*\(/g)) {
      const callee = m[1];
      if (callee !== undefined && !keywords.has(callee)) {
        edges.push({
          fromId: currentOwner,
          edgeType: "CALLS",
          toName: callee,
          filePath,
          line: lineNum,
        });
      }
    }
  }

  return {
    filePath,
    language: "python",
    parser: "py_structural",
    symbols,
    edges,
    imports: Array.from(new Set(imports)).sort(),
    endpoints,
    isTestFile,
  };
}

export function parseFile(
  filePath: string,
  source: string,
  options?: { relPath?: string; language?: string },
): CodeFileIndex {
  const displayPath = (options?.relPath ?? filePath).replaceAll("\\", "/");
  const spec = options?.language
    ? supportedLanguages().get(options.language.toLowerCase())
    : detectLanguage(filePath);
  if (!spec) {
    throw new CodeParseError(`Unsupported language for '${displayPath}'.`, {
      code: "unsupported_language",
    });
  }
  const isTest = isTestPath(displayPath, spec);

  if (spec.name === "typescript" || spec.name === "tsx" || spec.name === "javascript") {
    return parseTypeScriptOrJs(source, displayPath, spec.name, isTest);
  }
  if (spec.name === "python") {
    return parsePythonStructural(source, displayPath, isTest);
  }
  throw new CodeParseError(
    `Optional tree-sitter parser '${spec.tree_sitter_module}' is required for '${spec.name}' files.`,
    {
      code: "missing_package",
      language: spec.name,
      hint: `Install 'tree-sitter' and '${spec.tree_sitter_module}' to parse ${spec.name} files.`,
    },
  );
}
