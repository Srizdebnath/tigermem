/**
 * Read-only Cypher / openCypher query guard.
 *
 * Lexes queries while respecting quoted strings, backtick-quoted identifiers,
 * and comments so read queries containing words like DELETE inside literals or
 * identifiers pass while mutating clauses, multi-statement injections, and
 * write procedures are rejected with ValidationError(code="read_only_query").
 */

import { ValidationError } from "./errors.js";

const MUTATING_KEYWORDS = new Set([
  "CREATE",
  "MERGE",
  "DELETE",
  "DETACH",
  "SET",
  "REMOVE",
  "DROP",
  "ALTER",
  "LOAD",
  "FOREACH",
  "IMPORT",
  "EXPORT",
  "GRANT",
  "REVOKE",
  "DENY",
  "INSTALL",
  "UNINSTALL",
  "TRUNCATE",
  "COPY",
  "USE",
]);

const ALLOWED_READ_PROCEDURES = new Set([
  "db.labels",
  "db.propertykeys",
  "db.relationshiptypes",
  "db.indexes",
  "db.constraints",
  "db.schema.visualization",
  "db.schema.nodetypeproperties",
  "db.schema.reltypeproperties",
]);

const FORBIDDEN_PROC_SEGMENTS = new Set([
  "create",
  "merge",
  "delete",
  "detach",
  "set",
  "remove",
  "drop",
  "alter",
  "write",
  "mutate",
  "store",
  "export",
  "import",
  "clear",
  "purge",
  "reset",
  "kill",
  "terminate",
  "run",
  "do",
  "eval",
  "exec",
  "periodic",
  "load",
  "refactor",
]);

const PROC_NAME_RE = /^[A-Za-z_][A-Za-z0-9_.]*/;

type TokenKind = "WORD" | "IDENT" | "SEMI" | "LBRACE" | "RBRACE" | "DOT" | "OTHER";
type Token = [TokenKind, string];

function scanTokens(query: string): { tokens: Token[]; error: string | null } {
  const tokens: Token[] = [];
  let error: string | null = null;
  let i = 0;
  const n = query.length;

  while (i < n) {
    const ch = query[i] ?? "";

    if (/\s/.test(ch)) {
      i++;
      continue;
    }

    // Line comment: // ... or -- ...
    if ((ch === "/" && query[i + 1] === "/") || (ch === "-" && query[i + 1] === "-")) {
      const nl = query.indexOf("\n", i + 2);
      i = nl === -1 ? n : nl + 1;
      continue;
    }

    // Block comment: /* ... */
    if (ch === "/" && query[i + 1] === "*") {
      const end = query.indexOf("*/", i + 2);
      if (end === -1) {
        error = "unterminated block comment";
        break;
      }
      i = end + 2;
      continue;
    }

    // Quoted string literal
    if (ch === "'" || ch === '"') {
      const quote = ch;
      i++;
      while (i < n) {
        const c = query[i];
        if (c === "\\") {
          i += 2;
          continue;
        }
        if (c === quote) {
          if (query[i + 1] === quote) {
            i += 2;
            continue;
          }
          i++;
          break;
        }
        i++;
      }
      continue;
    }

    // Backtick-quoted identifier
    if (ch === "`") {
      i++;
      while (i < n) {
        if (query[i] === "`") {
          if (query[i + 1] === "`") {
            i += 2;
            continue;
          }
          i++;
          break;
        }
        i++;
      }
      tokens.push(["IDENT", ""]);
      continue;
    }

    // Word (identifier / keyword)
    if (/[A-Za-z_]/.test(ch)) {
      const start = i;
      i++;
      while (i < n && /[A-Za-z0-9_]/.test(query[i] ?? "")) {
        i++;
      }
      tokens.push(["WORD", query.slice(start, i)]);
      continue;
    }

    // Numeric literal
    if (/[0-9]/.test(ch)) {
      i++;
      while (i < n && /[A-Za-z0-9.]/.test(query[i] ?? "")) {
        i++;
      }
      continue;
    }

    if (ch === ";") tokens.push(["SEMI", ";"]);
    else if (ch === "{") tokens.push(["LBRACE", "{"]);
    else if (ch === "}") tokens.push(["RBRACE", "}"]);
    else if (ch === ".") tokens.push(["DOT", "."]);
    else tokens.push(["OTHER", ch]);
    i++;
  }

  return { tokens, error };
}

function extractProcName(tokens: Token[], startIdx: number): string {
  const parts: string[] = [];
  let idx = startIdx;
  while (idx < tokens.length) {
    const tok = tokens[idx];
    if (tok && tok[0] === "WORD") {
      parts.push(tok[1]);
      idx++;
      if (tokens[idx]?.[0] === "DOT") {
        idx++;
        continue;
      }
      break;
    }
    break;
  }
  return parts.join(".");
}

export function assertReadOnlyCypher(query: string): string {
  if (typeof query !== "string") {
    throw new ValidationError("Cypher query must be a string", {
      code: "read_only_query",
      field: "query",
      hint: "Pass a single read-only MATCH/RETURN Cypher query string.",
    });
  }

  const stripped = query.trim();
  if (!stripped) {
    throw new ValidationError("Cypher query cannot be empty", {
      code: "read_only_query",
      field: "query",
      hint: "Pass a single read-only MATCH/RETURN Cypher query string.",
    });
  }

  const { tokens, error } = scanTokens(stripped);
  if (error) {
    throw new ValidationError(`Malformed Cypher query: ${error}`, {
      code: "read_only_query",
      field: "query",
      hint: "Close all block comments before executing the query.",
    });
  }

  if (tokens.length === 0) {
    throw new ValidationError("Cypher query contains no executable clauses", {
      code: "read_only_query",
      field: "query",
      hint: "Pass a single read-only MATCH/RETURN Cypher query string.",
    });
  }

  // Reject multi-statement queries
  for (let idx = 0; idx < tokens.length; idx++) {
    if (tokens[idx]?.[0] === "SEMI" && idx < tokens.length - 1) {
      throw new ValidationError("Multiple Cypher statements are not allowed in read-only mode", {
        code: "read_only_query",
        field: "query",
        hint: "Submit a single read-only statement without trailing statements.",
      });
    }
  }

  for (let idx = 0; idx < tokens.length; idx++) {
    const tok = tokens[idx];
    if (!tok || tok[0] !== "WORD") continue;
    const upper = tok[1].toUpperCase();

    if (MUTATING_KEYWORDS.has(upper)) {
      throw new ValidationError(
        `Mutating Cypher clause '${upper}' is not allowed in read-only mode`,
        {
          code: "read_only_query",
          field: "query",
          hint: "Use TigerMem write APIs (entities/relations/insert) for mutations.",
        },
      );
    }

    if (upper === "CALL") {
      const nextTok = tokens[idx + 1];
      if (!nextTok) {
        throw new ValidationError("Incomplete CALL clause in read-only mode", {
          code: "read_only_query",
          field: "query",
          hint: "Only safe read-only CALL subqueries or introspection procedures are permitted.",
        });
      }
      // Inline subquery: CALL { ... } -> inner tokens checked by same loop
      if (nextTok[0] === "LBRACE") continue;

      const procName = extractProcName(tokens, idx + 1);
      const lowerProc = procName.toLowerCase();
      if (!procName || !PROC_NAME_RE.test(procName)) {
        throw new ValidationError("Disallowed CALL target in read-only mode", {
          code: "read_only_query",
          field: "query",
          hint: "Only explicitly read-only db.* introspection procedures are allowed.",
        });
      }
      if (!ALLOWED_READ_PROCEDURES.has(lowerProc)) {
        const segments = lowerProc.split(".");
        if (segments.some((s) => FORBIDDEN_PROC_SEGMENTS.has(s))) {
          throw new ValidationError(
            `Mutating procedure CALL '${procName}' is not allowed in read-only mode`,
            {
              code: "read_only_query",
              field: "query",
              hint: "Use TigerMem write APIs instead of mutating procedures.",
            },
          );
        }
        throw new ValidationError(`Procedure CALL '${procName}' is not allowed in read-only mode`, {
          code: "read_only_query",
          field: "query",
          hint: "Only explicitly allowlisted read-only procedures are permitted.",
        });
      }
    }
  }

  return stripped;
}

export function isReadOnlyCypher(query: string): boolean {
  try {
    assertReadOnlyCypher(query);
    return true;
  } catch {
    return false;
  }
}
