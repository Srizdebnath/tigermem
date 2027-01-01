from __future__ import annotations

import hashlib
import math
import re
import unicodedata
from collections.abc import Mapping
from datetime import date
from functools import lru_cache
from typing import Any, TypeVar

from .errors import FIND_HINT, ValidationError

__all__ = [
    "MAX_ID_BYTES",
    "MAX_JSON_DEPTH",
    "MAX_SAFE_INTEGER",
    "RESERVED_ID_PREFIXES",
    "canonical_entity_id",
    "chunk_id",
    "clean_name",
    "content_hash",
    "decision_id",
    "embedding_id",
    "embedding_key",
    "entity_id",
    "entity_merge_id",
    "evidence_id",
    "fold_name",
    "hash_parts",
    "merge_entry_id",
    "namespace_problem",
    "normalize_rel_type",
    "normalize_source_text",
    "normalize_text",
    "number_text",
    "preference_id",
    "preference_key",
    "profile_id",
    "quote_label",
    "quote_reltype",
    "reject_proto_keys",
    "relation_id",
    "require_clean_json",
    "require_id_size",
    "require_identifier",
    "require_json_depth",
    "require_namespace",
    "require_no_control",
    "require_str",
    "require_unit",
    "slug",
    "source_node_id",
    "source_version_id",
    "step_id",
    "text_digest",
    "text_version_id",
    "tombstone_id",
    "trace_of_step",
    "type_name",
]

MAX_JSON_DEPTH = 64
MAX_SAFE_INTEGER = 2**53 - 1
MAX_ID_BYTES = 1024

_T = TypeVar("_T")

_PROTO_KEY_ERROR = "property and external id keys cannot be '__proto__'"
_ATOMS = frozenset({str, int, float, bool, type(None)})

_SURROGATE_RE = re.compile(r"[\ud800-\udfff]")
_UNSTORABLE_RE = re.compile(r"[\x00\ud800-\udfff]")
_CONTROL_RE = re.compile(r"[\x00-\x1f\x7f-\x9f\ud800-\udfff]")
_LINE_CONTROL_RE = re.compile(r"[\x00-\x08\x0b\x0c\x0e-\x1f\x7f-\x9f\ud800-\udfff]")
_WS_RE = re.compile(r"\s+")
_IDENT_RE = re.compile(r"^[A-Za-z_][A-Za-z0-9_]*$")
_HIDDEN_RE = re.compile("[\u00ad\u17b4\u17b5\u200b\u2060\u3164\ufeff\uffa0]")
_TRADE_MARKS_RE = re.compile("[\u00a9\u00ae\u2120\u2122]")
_FORMAT_RE = re.compile(
    "[\u00ad\u061c\u180e\u200b-\u200f\u202a-\u202e\u2060-\u2064\u2066-\u206f\ufeff]"
)
_HAN_KANA = (
    "\u3005\u3007\u3021-\u3029\u3038-\u303b\u3041-\u30ff\u31f0-\u31ff"
    "\u3400-\u4dbf\u4e00-\u9fff\uf900-\ufaff\U00020000-\U000323af"
)
_HAN_KANA_GAP_RE = re.compile(f"(?<=[{_HAN_KANA}])\\s+(?=[{_HAN_KANA}])")
_LEGAL_SPA_RE = re.compile(r"(?<![^\s,])(?:SpA|S\.[Pp]\.A)\.?$")
_APOSTROPHE_RE = re.compile(r"(?<=\w)['\u2019](?=\w)")
_DOTTED_RE = re.compile(r"(?:(?<!\w)(?<![a-z]\.)|(?<=\w[a-z]\.))(?:[a-z]\.)+[a-z]\.?$")
_LEADING_DOT_RE = re.compile(r"(?<![\w.])\.(?=[0-9A-Za-z\x80-\U0010ffff])")
_SIGN_RE = re.compile(r"(?<!\S)[-\u2212](?=\d)")
_CAMEL_RE = re.compile(r"(?<=[a-z])(?=[A-Z])|(?<=[A-Z])(?=[A-Z][a-z])")
_DIGIT_LETTER_RE = re.compile(r"(?<=[0-9])(?=[A-Z])")
_NON_IDENT_RE = re.compile(r"[^\w]+", re.UNICODE)
_SYMBOL_WORDS = (("+", " plus "), ("#", " sharp "), ("%", " percent "), ("!", " bang "))
_SIGN_WORD = " minus "
_DOT_WORD = " dot "

_ENTITY_SUFFIXES = frozenset(
    {
        "inc",
        "incorporated",
        "corp",
        "corporation",
        "co",
        "company",
        "ltd",
        "limited",
        "llc",
        "llp",
        "lp",
        "plc",
        "group",
        "holdings",
        "gmbh",
        "ag",
        "sa",
        "nv",
        "sas",
        "pty",
        "kk",
        "bv",
        "ab",
        "oy",
        "srl",
        "pvt",
        "the",
    }
)

_ORG_TYPES = frozenset(
    {
        "company",
        "organization",
        "organisation",
        "org",
        "corporation",
        "corp",
        "business",
        "firm",
        "institution",
        "agency",
        "employer",
        "vendor",
        "bank",
    }
)

RESERVED_ID_PREFIXES = frozenset(
    {
        "relation",
        "preference",
        "decision",
        "decisionstep",
        "profile",
        "source",
        "sv",
        "evidence",
        "entitymerge",
        "tombstone",
        "entityembedding",
    }
)


def _has_surrogate(text: str) -> bool:
    return _SURROGATE_RE.search(text) is not None


def _unstorable(text: str) -> bool:
    return _UNSTORABLE_RE.search(text) is not None


def _has_control(text: str, *, lines: bool = False) -> bool:
    return (_LINE_CONTROL_RE if lines else _CONTROL_RE).search(text) is not None


def _is_blank(value: str) -> bool:
    return not _FORMAT_RE.sub("", value).strip()


def _is_unicode_format(ch: str) -> bool:
    return unicodedata.category(ch) == "Cf"


def _strip_invisible(text: str) -> str:
    return "".join(ch for ch in text if not _is_unicode_format(ch) and ch not in "\u17b4\u17b5\u3164\uffa0")


def _strip_punct_keep_symbols(text: str) -> str:
    out: list[str] = []
    for ch in text:
        cat = unicodedata.category(ch)
        if cat[0] in ("L", "N", "M", "S", "Z") or ch == "_":
            out.append(ch)
        else:
            out.append(" ")
    return "".join(out)


def _pad_symbols(text: str) -> str:
    out: list[str] = []
    for ch in text:
        if unicodedata.category(ch)[0] == "S":
            out.append(f" {ch} ")
        else:
            out.append(ch)
    return "".join(out)


def _has_alnum(text: str) -> bool:
    return any(unicodedata.category(ch)[0] in ("L", "N") for ch in text)


def reject_proto_keys(value: _T) -> _T:
    """Reject '__proto__' keys at any depth inside mappings or sequences."""
    if type(value) is dict and "__proto__" not in value and all(type(item) in _ATOMS for item in value.values()):
        return value
    pending: list[Any] = [value]
    seen: set[int] = set()
    while pending:
        item = pending.pop()
        if type(item) in _ATOMS or not isinstance(item, Mapping | list | tuple) or id(item) in seen:
            continue
        seen.add(id(item))
        if isinstance(item, Mapping):
            if "__proto__" in item:
                raise ValidationError(_PROTO_KEY_ERROR)
            pending.extend(item.values())
        else:
            pending.extend(item)
    return value


def require_json_depth(name: str, value: object) -> None:
    """Iteratively ensure JSON nesting does not exceed MAX_JSON_DEPTH."""
    pending: list[tuple[object, int]] = [(value, 0)]
    while pending:
        item, depth = pending.pop()
        if depth > MAX_JSON_DEPTH:
            raise ValidationError(f"{name} is nested too deeply; keep it under {MAX_JSON_DEPTH} levels")
        if isinstance(item, Mapping):
            pending.extend((child, depth + 1) for child in item.values())
        elif isinstance(item, list | tuple):
            pending.extend((child, depth + 1) for child in item)


def _unsafe_integer(name: str, key: str | None) -> ValidationError:
    target = "it" if key is None else repr(key)
    return ValidationError(
        f"{name} integer is outside the safe range; store {target} as a string",
        field=key or name,
    )


def require_clean_json(
    name: str,
    value: object,
    depth: int = 0,
    *,
    safe_ints: bool = True,
    key: str | None = None,
) -> None:
    """Validate that a JSON value is bounded, safe-integer, finite, and UTF-8 clean."""
    if depth > MAX_JSON_DEPTH:
        raise ValidationError(f"{name} is nested too deeply; keep it under {MAX_JSON_DEPTH} levels")
    if isinstance(value, str):
        if _unstorable(value):
            raise ValidationError(f"{name} values cannot contain NUL or unpaired surrogate characters")
    elif value is None or isinstance(value, bool):
        return
    elif isinstance(value, int):
        if safe_ints and abs(value) > MAX_SAFE_INTEGER:
            raise _unsafe_integer(name, key)
    elif isinstance(value, float):
        if not math.isfinite(value):
            raise ValidationError(f"{name} cannot hold NaN or Infinity; use a finite number or a string")
        if safe_ints and value.is_integer() and abs(value) > MAX_SAFE_INTEGER:
            raise _unsafe_integer(name, key)
    elif isinstance(value, date):
        raise ValidationError(f"{name} cannot hold {type_name(value)} values; use an ISO 8601 string")
    elif isinstance(value, Mapping):
        for k, item in value.items():
            if not isinstance(k, str):
                raise ValidationError(f"{name} keys must be strings")
            if _has_control(k):
                raise ValidationError(f"{name} keys cannot contain control or surrogate characters")
            require_clean_json(name, item, depth + 1, safe_ints=safe_ints, key=key if depth else k)
    elif isinstance(value, list | tuple):
        for item in value:
            require_clean_json(name, item, depth + 1, safe_ints=safe_ints, key=key)
    else:
        raise ValidationError(f"{name} cannot hold {type_name(value)} values; use plain JSON")


def number_text(value: int | float) -> str:
    """Format a number identically across Python and TypeScript error messages."""
    try:
        number = float(value)
    except OverflowError:
        return "inf" if value > 0 else "-inf"
    if number.is_integer() and abs(number) < 1e16 and str(number) != "-0.0":
        return str(int(number))
    return repr(number)


def type_name(value: object) -> str:
    """Return a cross-SDK type name for validation messages."""
    if value is None:
        return "null"
    if isinstance(value, bool):
        return "boolean"
    if isinstance(value, int | float):
        return "number"
    if isinstance(value, str):
        return "string"
    if isinstance(value, list | tuple):
        return "array"
    if isinstance(value, date):
        return "Date"
    if isinstance(value, Mapping):
        return "object"
    return type(value).__name__


def require_no_control(label: str, value: str, field: str | None = None) -> None:
    if _has_control(value):
        raise ValidationError(f"{label} cannot contain control or surrogate characters", field=field)


def require_str(label: str, value: object, field: str | None = None) -> None:
    if field is None and (last := label.rsplit(" ", 1)[-1]) != "id":
        field = last
    if not isinstance(value, str):
        raise ValidationError(f"{label} must be a string, got {type_name(value)}", field=field)
    if _is_blank(value):
        raise ValidationError(f"{label} cannot be empty", field=field)
    require_no_control(label, value, field)


def require_unit(label: str, value: object, *, finite: bool = False, field: str | None = None) -> None:
    if isinstance(value, bool) or not isinstance(value, int | float):
        raise ValidationError(f"{label} must be a number, got {type_name(value)}", field=field)
    if finite and not math.isfinite(value):
        raise ValidationError(f"{label} must be a finite number", field=field)
    if not 0.0 <= value <= 1.0:
        raise ValidationError(f"{label} must be between 0 and 1, got {number_text(value)}", field=field)


def require_namespace(value: object) -> None:
    require_str("namespace", value, "namespace")
    assert isinstance(value, str)
    if value != value.strip():
        raise ValidationError("namespace cannot start or end with whitespace", field="namespace")


def namespace_problem(value: str) -> str | None:
    """Return a description if a namespace violates invisible-char, NFC, or byte-length rules."""
    if _FORMAT_RE.search(value) or _HIDDEN_RE.search(value) or any(_is_unicode_format(ch) for ch in value):
        return f"namespace {value!r} holds an invisible character; remove it"
    if normalize_text(value) != value:
        return f"namespace {value!r} is not in Unicode NFC form, so it would differ from the same text in NFC; use NFC"
    size = len(value.encode("utf-8"))
    if size > MAX_ID_BYTES:
        return f"namespace is too long ({size} bytes); keep namespaces under {MAX_ID_BYTES} bytes"
    return None


def require_id_size(kind: str, oid: str) -> None:
    size = len(oid.encode("utf-8"))
    if size > MAX_ID_BYTES:
        raise ValidationError(f"{kind} id is too long ({size} bytes); keep ids under {MAX_ID_BYTES} bytes")


def hash_parts(*parts: str | None) -> str:
    """Compute a deterministic 24-hex-char BLAKE2b-96 digest of tagged, length-prefixed parts."""
    encoded = "".join("N\x00" if part is None else f"S{len(part)}\x00{part}\x00" for part in parts)
    return hashlib.blake2b(encoded.encode("utf-8"), digest_size=12).hexdigest()


def content_hash(content: bytes) -> str:
    """Compute a 24-hex-char BLAKE2b-96 digest of raw bytes."""
    return hashlib.blake2b(content, digest_size=12).hexdigest()


def normalize_text(value: str) -> str:
    """NFC-normalize text so IDs, stored fields, and filters share one byte representation."""
    return unicodedata.normalize("NFC", value)


def clean_name(value: str) -> str:
    """Strip invisible characters that never affect reading, NFC-normalize, and trim."""
    return normalize_text(_HIDDEN_RE.sub("", value)).strip()


def normalize_source_text(text: str) -> str:
    """Normalize CRLF/CR to LF and strip a single leading UTF-8 BOM."""
    return text.removeprefix("\ufeff").replace("\r\n", "\n").replace("\r", "\n")


def fold_name(value: str) -> str:
    """NFKC-normalize and casefold text, mapping Turkic dotted capital I (U+0130) to 'i'."""
    return unicodedata.normalize("NFKC", unicodedata.normalize("NFKC", value).replace("\u0130", "i").casefold())


def preference_key(key: str) -> str:
    return fold_name(key)


def _name_slug(text: str) -> str:
    return _WS_RE.sub("-", fold_name(text).strip())


def slug(text: str) -> str:
    """Lowercase text, collapse whitespace runs to single hyphens, and NFC-normalize."""
    return normalize_text(_WS_RE.sub("-", text.strip().lower()))


def _is_org_type(entity_type: str) -> bool:
    return slug(normalize_text(entity_type)) in _ORG_TYPES


def _spell_symbols(text: str) -> str:
    cleaned = _LEADING_DOT_RE.sub(_DOT_WORD, unicodedata.normalize("NFKC", _TRADE_MARKS_RE.sub("", text)))
    cleaned = _SIGN_RE.sub(_SIGN_WORD, cleaned)
    for symbol, word in _SYMBOL_WORDS:
        cleaned = cleaned.replace(symbol, word)
    return cleaned


def _undot_suffix(match: re.Match[str]) -> str:
    joined = match.group().replace(".", "")
    return joined if joined in _ENTITY_SUFFIXES else match.group()


def _cut_legal_spa(name: str) -> str:
    match = _LEGAL_SPA_RE.search(name)
    if match and _has_alnum(name[: match.start()]):
        return name[: match.start()]
    return name


def _canonical_name(entity_type: str, name: str) -> str:
    cleaned = _strip_invisible(name)
    stripped = _TRADE_MARKS_RE.sub("", cleaned).replace("\u0640", "").strip()
    is_org = _is_org_type(entity_type)
    folded = fold_name(_cut_legal_spa(stripped) if is_org else stripped)
    folded = _APOSTROPHE_RE.sub("", folded)
    folded = _HAN_KANA_GAP_RE.sub("", folded)
    if is_org:
        folded = _DOTTED_RE.sub(_undot_suffix, folded)
    words: list[str] = []
    for i, part in enumerate(_LEADING_DOT_RE.split(folded)):
        part_text = _strip_punct_keep_symbols(_pad_symbols(_spell_symbols(part)))
        part_words = part_text.split()
        if i and part_words:
            part_words[0] = f"{_DOT_WORD.strip()}-{part_words[0]}"
        words.extend(part_words)
    if is_org:
        if words and words[0] == "the":
            words = words[1:]
        while len(words) > 1 and words[-1] in _ENTITY_SUFFIXES:
            words = words[:-1]
    return "-".join(words) if words else _name_slug(name)


def _reject_type_colon(entity_type: str) -> None:
    if ":" in entity_type:
        raise ValidationError(
            f"entity type {entity_type!r} cannot contain ':', which separates an entity id's type and name",
            field="type",
        )


@lru_cache(maxsize=1 << 14)
def _entity_id_cached(entity_type: str, name: str) -> str:
    cleaned_type = clean_name(entity_type)
    return f"{slug(cleaned_type)}:{_canonical_name(cleaned_type, name)}"


def entity_id(type: str, name: str) -> str:
    """Derive deterministic entity id '<slug(type)>:<canonical_name>'."""
    require_str("entity type", type)
    require_str("entity name", name)
    _reject_type_colon(type)
    return _entity_id_cached(type, name)


def _canonical_id_raw(eid: str | None) -> str | None:
    if not isinstance(eid, str) or ":" not in eid:
        return eid
    prefix, name = eid.split(":", 1)
    return f"{slug(prefix)}:{_name_slug(name)}"


def canonical_entity_id(eid: str) -> str:
    """Canonicalize an explicit 'type:name' entity id."""
    require_str("entity id", eid)
    canon = _canonical_id_raw(eid)
    assert canon is not None
    if ":" not in canon:
        raise ValidationError(f"entity id must be 'type:name', e.g. 'person:jane', got {canon!r}; {FIND_HINT}")
    prefix_part, name_part = canon.split(":", 1)
    if not prefix_part.strip() or not name_part.strip():
        raise ValidationError(f"entity id must be 'type:name' with a non-empty prefix and name, got {canon!r}")
    return canon


@lru_cache(maxsize=1 << 14)
def _normalize_rel_type_cached(raw: str) -> str:
    step = _CAMEL_RE.sub("_", normalize_text(raw).strip()).lower()
    step = _NON_IDENT_RE.sub("_", step).strip("_").upper()
    return normalize_text(_DIGIT_LETTER_RE.sub("_", step))


def normalize_rel_type(type: str) -> str:
    """Normalize a relation type to UPPER_SNAKE_CASE."""
    require_str("relation type", type)
    normalized = _normalize_rel_type_cached(type)
    if not normalized:
        raise ValidationError(
            "relation type cannot be empty; use a verb phrase, e.g. 'works at' or 'WORKS_AT'",
            field="type",
        )
    return normalized


def relation_id(from_entity: str, type: str, to_entity: str) -> str:
    """Derive deterministic relation id."""
    require_str("from_entity", from_entity)
    require_str("to_entity", to_entity)
    return f"relation:{hash_parts(_canonical_id_raw(from_entity), normalize_rel_type(type), _canonical_id_raw(to_entity))}"


def preference_id(subject_entity: str, stance: str, key: str, value_entity: str) -> str:
    """Derive deterministic preference id."""
    require_str("subject_entity", subject_entity)
    require_str("preference stance", stance)
    require_str("preference key", key)
    require_str("value_entity", value_entity)
    return (
        f"preference:{hash_parts(_canonical_id_raw(subject_entity), stance, preference_key(key), _canonical_id_raw(value_entity))}"
    )


def decision_id(actor_entity: str | None, title: str) -> str:
    """Derive deterministic decision trace id."""
    if actor_entity is not None:
        require_str("actor_entity", actor_entity)
    require_str("decision title", title)
    return f"decision:{hash_parts(_canonical_id_raw(actor_entity), normalize_text(title))}"


def profile_id(subject_entity: str) -> str:
    require_str("subject_entity", subject_entity)
    return f"profile:{_canonical_id_raw(subject_entity)}"


def source_node_id(source_id: str) -> str:
    require_str("source_id", source_id)
    return f"source:{source_id}"


def source_version_id(source_id: str, content_hash_value: str) -> str:
    require_str("source_id", source_id)
    return f"sv:{hash_parts(source_id, content_hash_value)}"


def text_digest(text: str, sizes: tuple[int, int] | None = None) -> str:
    digest = content_hash(text.encode("utf-8"))
    return digest if sizes is None else content_hash(f"{digest}:{sizes[0]}:{sizes[1]}".encode("utf-8"))


def text_version_id(source_id: str, text: str, sizes: tuple[int, int] | None = None) -> str:
    return source_version_id(source_id, text_digest(text, sizes))


def chunk_id(source_version: str, index: int) -> str:
    return f"{source_version}:chunk:{index}"


def evidence_id(
    target_id: str,
    source_id: str,
    source_version: str,
    chunk_id_value: str | None,
    quote: str | None,
    start_offset: int | None,
    end_offset: int | None,
) -> str:
    start_s = None if start_offset is None else str(start_offset)
    end_s = None if end_offset is None else str(end_offset)
    return f"evidence:{hash_parts(target_id, source_id, source_version, chunk_id_value, quote, start_s, end_s)}"


def entity_merge_id(survivor_id: str, absorbed_id: str) -> str:
    require_str("survivor_id", survivor_id)
    require_str("absorbed_id", absorbed_id)
    return f"entitymerge:{hash_parts(survivor_id, absorbed_id)}"


def tombstone_id(kind: str, target_id: str, deleted_at: str) -> str:
    return f"tombstone:{hash_parts(kind, target_id, deleted_at)}"


def embedding_id(entity_id_value: str) -> str:
    return f"entityembedding:{entity_id_value}"


def embedding_key(model: str | None, text: str) -> str:
    return hash_parts(model, text)


def merge_entry_id(merge_id: str, kind: str, seq: int) -> str:
    return f"{merge_id}:{kind}:{seq}"


def step_id(trace_id: str, order: int) -> str:
    return f"decisionstep:{trace_id}:step:{order}"


def trace_of_step(sid: str) -> str:
    return sid[len("decisionstep:") :].rsplit(":step:", 1)[0]


def quote_label(name: str) -> str:
    if not name or not name.strip():
        raise ValidationError("label / type names cannot be empty")
    if _IDENT_RE.fullmatch(name):
        return name
    return f"`{name.replace('`', '``')}`"


quote_reltype = quote_label


def require_identifier(name: str, what: str = "property name") -> str:
    if not _IDENT_RE.fullmatch(name):
        raise ValidationError(f"{what} {name!r} must be a plain identifier of letters, digits, and underscores")
    return name
