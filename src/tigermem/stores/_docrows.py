"""Shared JSON document encoding, composite keys, and error helpers for stores."""

from __future__ import annotations

import json
import math
import re
from typing import Any

PK_SEP = "\x1f"
EDGE_KEY_SEP = "#"

_FORBIDDEN_KEYS = frozenset({"__proto__", "constructor", "prototype"})

try:
    from tigermem.errors import StoreError, TransientError, ValidationError  # type: ignore[import-not-found]
except ImportError:
    class _TigerMemStoreBaseError(Exception):
        """Fallback error aligned with tigermem.errors contract."""

        def __init__(
            self,
            message: str,
            *,
            code: str = "store_error",
            field: str | None = None,
            hint: str | None = None,
            retryable: bool = False,
        ) -> None:
            super().__init__(message)
            self.code = code
            self.field = field
            self.hint = hint
            self.retryable = retryable

        def __repr__(self) -> str:
            return f"{type(self).__name__}(code={self.code!r}, message={str(self)!r})"

    class StoreError(_TigerMemStoreBaseError):  # type: ignore[no-redef]
        """Raised for storage backend errors."""

        def __init__(
            self,
            message: str,
            *,
            code: str = "store_error",
            field: str | None = None,
            hint: str | None = None,
            retryable: bool = False,
        ) -> None:
            super().__init__(
                message,
                code=code,
                field=field,
                hint=hint,
                retryable=retryable,
            )

    class TransientError(StoreError):  # type: ignore[no-redef]
        """Raised for retryable transient transport or backend failures."""

        def __init__(
            self,
            message: str,
            *,
            code: str = "transient_error",
            field: str | None = None,
            hint: str | None = None,
            retryable: bool = True,
        ) -> None:
            super().__init__(
                message,
                code=code,
                field=field,
                hint=hint,
                retryable=retryable,
            )

    class ValidationError(_TigerMemStoreBaseError):  # type: ignore[no-redef]
        """Raised for invalid caller input."""

        def __init__(
            self,
            message: str,
            *,
            code: str = "invalid_input",
            field: str | None = None,
            hint: str | None = None,
            retryable: bool = False,
        ) -> None:
            super().__init__(
                message,
                code=code,
                field=field,
                hint=hint,
                retryable=retryable,
            )


def _check_json_value(value: Any, *, field: str) -> None:
    """Reject non-finite floats and forbidden prototype-pollution keys."""
    if isinstance(value, float) and (math.isnan(value) or math.isinf(value)):
        raise ValidationError(
            f"Non-finite float not allowed in {field}.",
            code="invalid_input",
            field=field,
        )
    if isinstance(value, dict):
        for k, v in value.items():
            if not isinstance(k, str):
                raise ValidationError(
                    f"JSON object keys in {field} must be strings.",
                    code="invalid_input",
                    field=field,
                )
            if k in _FORBIDDEN_KEYS:
                raise ValidationError(
                    f"Forbidden key {k!r} in {field}.",
                    code="invalid_input",
                    field=field,
                )
            _check_json_value(v, field=field)
    elif isinstance(value, (list, tuple)):
        for item in value:
            _check_json_value(item, field=field)


def encode_doc(doc: dict[str, Any] | None, *, field: str = "doc") -> str:
    """Encode a property dictionary into deterministic UTF-8 JSON."""
    if doc is None:
        return "{}"
    if not isinstance(doc, dict):
        raise ValidationError(
            f"Expected dict for {field}, got {type(doc).__name__}.",
            code="invalid_input",
            field=field,
        )
    _check_json_value(doc, field=field)
    try:
        return json.dumps(doc, sort_keys=True, ensure_ascii=False, separators=(",", ":"), allow_nan=False)
    except (TypeError, ValueError) as exc:
        raise ValidationError(
            f"Could not JSON-encode {field}: {exc}",
            code="invalid_input",
            field=field,
        ) from exc


def decode_doc(raw: Any, *, context: str = "record") -> dict[str, Any]:
    """Decode a stored JSON document and detect corruption strictly."""
    if isinstance(raw, dict):
        return dict(raw)
    if raw is None or raw == "":
        return {}
    if not isinstance(raw, (str, bytes, bytearray)):
        raise StoreError(
            f"Corrupt JSON document for {context}: expected string, got {type(raw).__name__}.",
            code="store_error",
            hint="Inspect stored TMNode/TMEdge doc payload for schema corruption.",
        )
    try:
        parsed = json.loads(raw)
    except json.JSONDecodeError as exc:
        raise StoreError(
            f"Corrupt JSON document for {context}: {exc.msg} at position {exc.pos}.",
            code="store_error",
            hint="The stored JSON payload could not be parsed; check for truncation or bad writes.",
        ) from exc
    if not isinstance(parsed, dict):
        raise StoreError(
            f"Corrupt JSON document for {context}: expected JSON object, got {type(parsed).__name__}.",
            code="store_error",
            hint="Every TMNode/TMEdge doc payload must be a JSON object.",
        )
    return parsed


def node_pk(ns: str, label: str, node_id: str) -> str:
    """Build composite primary key `<ns>\\x1f<label>\\x1f<node_id>`."""
    for name, val in (("ns", ns), ("label", label), ("node_id", node_id)):
        if not isinstance(val, str) or not val:
            raise ValidationError(f"{name} must be a non-empty string.", code="invalid_input", field=name)
        if PK_SEP in val or "\x00" in val:
            raise ValidationError(
                f"{name} contains forbidden control separator character.",
                code="invalid_input",
                field=name,
            )
    return f"{ns}{PK_SEP}{label}{PK_SEP}{node_id}"


def parse_node_pk(pk: str) -> tuple[str, str, str]:
    """Parse composite primary key `<ns>\\x1f<label>\\x1f<node_id>`."""
    parts = pk.split(PK_SEP)
    if len(parts) != 3 or not all(parts):
        raise StoreError(
            f"Corrupt TMNode primary key format (expected 3 parts, got {len(parts)}).",
            code="store_error",
        )
    return parts[0], parts[1], parts[2]


def edge_key(edge_id: str, revision: int) -> str:
    """Build TMEdge DISCRIMINATOR key `<edge_id>#<revision>`."""
    if not isinstance(edge_id, str) or not edge_id:
        raise ValidationError("edge_id must be a non-empty string.", code="invalid_input", field="edge_id")
    if isinstance(revision, bool) or not isinstance(revision, int) or revision < 1:
        raise ValidationError("revision must be a positive integer.", code="invalid_input", field="revision")
    return f"{edge_id}{EDGE_KEY_SEP}{revision}"


def parse_edge_key(key: str) -> tuple[str, int]:
    """Parse TMEdge DISCRIMINATOR key `<edge_id>#<revision>`."""
    edge_id, sep, rev_str = key.rpartition(EDGE_KEY_SEP)
    if not sep or not edge_id or not rev_str.isdigit():
        raise StoreError(
            f"Corrupt TMEdge discriminator key {key!r}.",
            code="store_error",
        )
    rev = int(rev_str)
    if rev < 1:
        raise StoreError(
            f"Corrupt TMEdge revision in discriminator key {key!r}.",
            code="store_error",
        )
    return edge_id, rev


def match_props(doc: dict[str, Any], where: dict[str, Any] | None) -> bool:
    """Return True if all key/value filters in `where` match `doc`."""
    if not where:
        return True
    for k, expected in where.items():
        if doc.get(k) != expected:
            return False
    return True


_WRITE_KEYWORDS = re.compile(
    r"\b(CREATE|MERGE|DELETE|DETACH|SET|REMOVE|DROP|ALTER|INSERT|UPDATE|LOAD|INSTALL|CALL\s+dbms)\b",
    re.IGNORECASE,
)


def assert_read_only_cypher(query: str) -> None:
    """Reject mutating Cypher statements before dispatch."""
    if not isinstance(query, str) or not query.strip():
        raise ValidationError("Cypher query must be a non-empty string.", code="invalid_input", field="query")
    # Strip single/double quoted string literals and comments to reduce false positives.
    cleaned = re.sub(r"//[^\n]*", " ", query)
    cleaned = re.sub(r"/\*.*?\*/", " ", cleaned, flags=re.DOTALL)
    cleaned = re.sub(r"'(?:\\.|[^'\\])*'", "''", cleaned)
    cleaned = re.sub(r'"(?:\\.|[^"\\])*"', '""', cleaned)
    if _WRITE_KEYWORDS.search(cleaned):
        raise ValidationError(
            "Only read-only openCypher queries are allowed.",
            code="read_only_query",
            field="query",
            hint="Remove write clauses (CREATE, MERGE, SET, DELETE, REMOVE, DROP, ALTER).",
        )
