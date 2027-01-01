"""Read-only Cypher / openCypher query guard.

Tokenizes queries while respecting quoted string literals, backtick-quoted
identifiers, and comments so legitimate read queries containing words like
``DELETE`` inside strings or identifiers are allowed while mutating clauses,
multi-statement injections, and write procedures are rejected.
"""

from __future__ import annotations

import re
from typing import Final

from tigermem.errors import ValidationError

_MUTATING_KEYWORDS: Final[frozenset[str]] = frozenset(
    {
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
    }
)

_ALLOWED_READ_PROCEDURES: Final[frozenset[str]] = frozenset(
    {
        "db.labels",
        "db.propertykeys",
        "db.relationshiptypes",
        "db.indexes",
        "db.constraints",
        "db.schema.visualization",
        "db.schema.nodetypeproperties",
        "db.schema.reltypeproperties",
    }
)

_FORBIDDEN_PROC_SEGMENTS: Final[frozenset[str]] = frozenset(
    {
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
    }
)

_PROC_NAME_RE: Final[re.Pattern[str]] = re.compile(r"^[A-Za-z_][A-Za-z0-9_.]*")


def _scan_tokens(query: str) -> tuple[list[tuple[str, str]], list[str]]:
    """Lex Cypher into ``(kind, value)`` tokens outside comments/strings.

    Kinds emitted:
    - ``"WORD"``: unquoted identifier or keyword
    - ``"SEMI"``: ``;`` statement separator
    - ``"LBRACE"`` / ``"RBRACE"``: ``{`` / ``}``
    - ``"DOT"``: ``.``
    - ``"OTHER"``: other significant punctuation
    """
    tokens: list[tuple[str, str]] = []
    warnings: list[str] = []
    i = 0
    n = len(query)

    while i < n:
        ch = query[i]

        # Skip whitespace
        if ch.isspace():
            i += 1
            continue

        # Single-line comment: // ... or -- ...
        if (ch == "/" and i + 1 < n and query[i + 1] == "/") or (
            ch == "-" and i + 1 < n and query[i + 1] == "-"
        ):
            nl = query.find("\n", i + 2)
            i = n if nl == -1 else nl + 1
            continue

        # Block comment: /* ... */
        if ch == "/" and i + 1 < n and query[i + 1] == "*":
            end = query.find("*/", i + 2)
            if end == -1:
                warnings.append("unterminated block comment")
                break
            i = end + 2
            continue

        # Single- or double-quoted string literal
        if ch in ("'", '"'):
            quote = ch
            i += 1
            while i < n:
                c = query[i]
                if c == "\\":
                    i += 2
                    continue
                if c == quote:
                    if i + 1 < n and query[i + 1] == quote:
                        i += 2
                        continue
                    i += 1
                    break
                i += 1
            continue

        # Backtick-quoted identifier
        if ch == "`":
            i += 1
            while i < n:
                if query[i] == "`":
                    if i + 1 < n and query[i + 1] == "`":
                        i += 2
                        continue
                    i += 1
                    break
                i += 1
            tokens.append(("IDENT", ""))
            continue

        # Word (identifier / keyword)
        if ch.isalpha() or ch == "_":
            start = i
            i += 1
            while i < n and (query[i].isalnum() or query[i] == "_"):
                i += 1
            tokens.append(("WORD", query[start:i]))
            continue

        # Digits (skip numeric literals)
        if ch.isdigit():
            i += 1
            while i < n and (query[i].isalnum() or query[i] == "."):
                i += 1
            continue

        if ch == ";":
            tokens.append(("SEMI", ";"))
        elif ch == "{":
            tokens.append(("LBRACE", "{"))
        elif ch == "}":
            tokens.append(("RBRACE", "}"))
        elif ch == ".":
            tokens.append(("DOT", "."))
        else:
            tokens.append(("OTHER", ch))
        i += 1

    return tokens, warnings


def _extract_proc_name(tokens: list[tuple[str, str]], start_idx: int) -> str:
    """Collect a dotted procedure name starting at ``start_idx``."""
    parts: list[str] = []
    idx = start_idx
    while idx < len(tokens):
        kind, val = tokens[idx]
        if kind == "WORD":
            parts.append(val)
            idx += 1
            if idx < len(tokens) and tokens[idx][0] == "DOT":
                idx += 1
                continue
            break
        break
    return ".".join(parts)


def assert_read_only_cypher(query: str) -> str:
    """Validate that ``query`` is a single read-only Cypher statement.

    Returns the stripped query on success.
    Raises ``ValidationError(code="read_only_query")`` if the query is empty,
    contains multiple statements, uses mutating clauses, or invokes a
    disallowed/mutating ``CALL`` procedure.
    """
    if not isinstance(query, str):
        raise ValidationError(
            "Cypher query must be a string",
            code="read_only_query",
            field="query",
            hint="Pass a single read-only MATCH/RETURN Cypher query string.",
        )

    stripped = query.strip()
    if not stripped:
        raise ValidationError(
            "Cypher query cannot be empty",
            code="read_only_query",
            field="query",
            hint="Pass a single read-only MATCH/RETURN Cypher query string.",
        )

    tokens, warnings = _scan_tokens(stripped)
    if warnings:
        raise ValidationError(
            f"Malformed Cypher query: {warnings[0]}",
            code="read_only_query",
            field="query",
            hint="Close all block comments before executing the query.",
        )

    if not tokens:
        raise ValidationError(
            "Cypher query contains no executable clauses",
            code="read_only_query",
            field="query",
            hint="Pass a single read-only MATCH/RETURN Cypher query string.",
        )

    # Reject multi-statement queries (any semicolon followed by more tokens)
    for idx, (kind, _) in enumerate(tokens):
        if kind == "SEMI" and idx < len(tokens) - 1:
            raise ValidationError(
                "Multiple Cypher statements are not allowed in read-only mode",
                code="read_only_query",
                field="query",
                hint="Submit a single read-only statement without trailing statements.",
            )

    for idx, (kind, val) in enumerate(tokens):
        if kind != "WORD":
            continue
        upper = val.upper()

        if upper in _MUTATING_KEYWORDS:
            raise ValidationError(
                f"Mutating Cypher clause '{upper}' is not allowed in read-only mode",
                code="read_only_query",
                field="query",
                hint="Use TigerMem write APIs (entities/relations/insert) for mutations.",
            )

        if upper == "CALL":
            next_idx = idx + 1
            if next_idx >= len(tokens):
                raise ValidationError(
                    "Incomplete CALL clause in read-only mode",
                    code="read_only_query",
                    field="query",
                    hint="Only safe read-only CALL subqueries or introspection procedures are permitted.",
                )
            # Inline subquery: CALL { ... } -> body tokens are checked in this same loop
            if tokens[next_idx][0] == "LBRACE":
                continue

            proc_name = _extract_proc_name(tokens, next_idx)
            lower_proc = proc_name.lower()
            if not proc_name or not _PROC_NAME_RE.match(proc_name):
                raise ValidationError(
                    "Disallowed CALL target in read-only mode",
                    code="read_only_query",
                    field="query",
                    hint="Only explicitly read-only db.* introspection procedures are allowed.",
                )
            segments = set(lower_proc.split("."))
            if lower_proc not in _ALLOWED_READ_PROCEDURES:
                if segments & _FORBIDDEN_PROC_SEGMENTS:
                    raise ValidationError(
                        f"Mutating procedure CALL '{proc_name}' is not allowed in read-only mode",
                        code="read_only_query",
                        field="query",
                        hint="Use TigerMem write APIs instead of mutating procedures.",
                    )
                raise ValidationError(
                    f"Procedure CALL '{proc_name}' is not allowed in read-only mode",
                    code="read_only_query",
                    field="query",
                    hint="Only explicitly allowlisted read-only procedures are permitted.",
                )

    return stripped


def is_read_only_cypher(query: str) -> bool:
    """Return ``True`` if ``query`` passes read-only validation, else ``False``."""
    try:
        assert_read_only_cypher(query)
        return True
    except ValidationError:
        return False


__all__ = ["assert_read_only_cypher", "is_read_only_cypher"]
