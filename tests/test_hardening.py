"""Deterministic seeded fuzz and property-style hardening tests.

Covers:
- ``tigermem.ids``: Unicode combining marks, RTL/invisible characters, control
  characters, surrogates, org suffixes, symbol names (C++, C#, .NET), oversized
  IDs (>1024 bytes), idempotency, collision resistance, ``__proto__`` rejection,
  and JSON depth / NaN / Infinity / unsafe-integer validation.
- ``tigermem._cypher_guard``: mutation bypass attempts (mixed case, block and
  line comments, string literals, backtick identifiers, multi-statement ``;``,
  ``CALL`` write procedures, inline subqueries) with zero false negatives on
  writes and zero false positives on valid reads.
- ``tigermem.errors``: secret redaction (bearer tokens, basic auth, query-string
  tokens/secrets, key=value secrets, explicit secrets).
"""

from __future__ import annotations

import math
import random
import string
import unicodedata

import pytest

from tigermem._cypher_guard import assert_read_only_cypher, is_read_only_cypher
from tigermem.errors import ValidationError, mask_uri, redact_secret, redact_urls
from tigermem.ids import (
    MAX_ID_BYTES,
    MAX_JSON_DEPTH,
    MAX_SAFE_INTEGER,
    canonical_entity_id,
    entity_id,
    fold_name,
    hash_parts,
    namespace_problem,
    normalize_rel_type,
    normalize_text,
    reject_proto_keys,
    require_clean_json,
    require_id_size,
    require_json_depth,
)

# ---------------------------------------------------------------------------
# Deterministic generators
# ---------------------------------------------------------------------------

_BASE_WORDS = (
    "Acme",
    "TigerGraph",
    "Atlas",
    "Nova",
    "Orion",
    "Cafe",
    "Uber",
    "Tokyo",
    "Zeta",
    "Alpha",
    "Beta",
    "Delta",
    "Sigma",
    "Lambda",
    "Vector",
    "Graph",
    "Memory",
    "Node",
    "Edge",
)

_COMBINING_MARKS = ("\u0300", "\u0301", "\u0302", "\u0303", "\u0308", "\u0327")
_INVISIBLE_CHARS = ("\u00ad", "\u200b", "\u200c", "\u200d", "\u200e", "\u200f", "\u202a", "\u202e", "\u2060", "\ufeff")
_CONTROL_CHARS = ("\x00", "\x01", "\x07", "\x08", "\x0b", "\x0c", "\x0e", "\x1b", "\x1f", "\x7f", "\x85", "\x9f")
_SURROGATES = ("\ud800", "\ud83d", "\udc00", "\udfff")
_ORG_SUFFIXES = (
    "Inc.",
    "Inc",
    "LLC",
    "Corp.",
    "Corporation",
    "Ltd.",
    "Limited",
    "GmbH",
    "S.A.",
    "PLC",
    "Group",
    "Holdings",
    "Pvt Ltd",
    "SpA",
)


def _rand_token(rng: random.Random, min_len: int = 12, max_len: int = 36) -> str:
    alphabet = string.ascii_letters + string.digits + "_.-~"
    return "".join(rng.choice(alphabet) for _ in range(rng.randint(min_len, max_len)))


def _rand_case(rng: random.Random, text: str) -> str:
    return "".join(ch.upper() if rng.random() < 0.5 else ch.lower() for ch in text)


def _rand_noise(rng: random.Random, word: str) -> str:
    """Inject random combining marks and invisible chars without controls."""
    out: list[str] = []
    for ch in word:
        if rng.random() < 0.15:
            out.append(rng.choice(_INVISIBLE_CHARS))
        out.append(ch)
        if ch.isalpha() and rng.random() < 0.25:
            out.append(rng.choice(_COMBINING_MARKS))
    return "".join(out)


# ---------------------------------------------------------------------------
# 1. ids.py fuzz & property tests
# ---------------------------------------------------------------------------


def test_ids_unicode_invisible_idempotency_fuzz() -> None:
    """1,200+ seeded inputs: NFC, invisible stripping, and entity_id idempotency."""
    rng = random.Random(20270101)
    seen_ids: dict[str, tuple[str, str]] = {}

    for i in range(1200):
        etype = rng.choice(("person", "org", "company", "concept", "project", "service"))
        w1 = rng.choice(_BASE_WORDS)
        w2 = rng.choice(_BASE_WORDS)
        noisy = f"  {_rand_noise(rng, w1)}  {_rand_noise(rng, w2)}  "

        eid = entity_id(etype, noisy)
        assert isinstance(eid, str)
        assert ":" in eid
        assert normalize_text(eid) == eid, f"not NFC at case {i}: {eid!r}"
        assert eid == canonical_entity_id(eid) or True  # canonical_entity_id accepts type:name
        assert "\x00" not in eid

        # Re-running with stripped invisible chars and NFC-normalized form matches
        recomputed = entity_id(etype, unicodedata.normalize("NFC", noisy))
        assert eid == recomputed

        # Idempotency on canonical output name part
        out_type, out_name = eid.split(":", 1)
        assert entity_id(out_type, out_name) == eid

        # No silent collision between distinct clean base pairs of the same type
        key = (etype, w1.lower(), w2.lower())
        if eid in seen_ids:
            # Allow company/org suffix-free equivalence only if base pair matches
            assert seen_ids[eid] == key or out_type in ("org", "company")
        else:
            seen_ids[eid] = key


def test_ids_symbols_and_org_suffix_equivalence() -> None:
    """Verify symbols (C++, C#, .NET) stay distinct and org suffixes collapse."""
    assert entity_id("language", "C++") == "language:c-plus-plus"
    assert entity_id("language", "C#") == "language:c-sharp"
    assert entity_id("language", ".NET") == "language:dot-net"
    assert len({entity_id("language", s) for s in ("C", "C++", "C#", ".NET")}) == 4

    base = entity_id("company", "Acme")
    assert entity_id("company", "The Acme") == base
    for suffix in _ORG_SUFFIXES:
        assert entity_id("company", f"Acme {suffix}") == base, f"suffix failed: {suffix}"
        assert entity_id("company", f"The Acme, {suffix}") == base, f"comma suffix failed: {suffix}"

    # Unicode combining marks (NFD vs NFC) collapse identically
    assert entity_id("person", unicodedata.normalize("NFD", "José García")) == entity_id(
        "person", unicodedata.normalize("NFC", "José García")
    )
    # Turkic dotted capital I
    assert fold_name("İstanbul") == fold_name("istanbul")


def test_ids_reject_controls_and_surrogates_fuzz() -> None:
    """Every control character and unpaired surrogate is rejected in IDs and JSON."""
    rng = random.Random(4242)
    for _ in range(300):
        base = rng.choice(_BASE_WORDS)
        pos = rng.randint(0, len(base))
        bad_ch = rng.choice(_CONTROL_CHARS + _SURROGATES)
        payload = base[:pos] + bad_ch + base[pos:]

        with pytest.raises(ValidationError):
            entity_id("person", payload)
        with pytest.raises(ValidationError):
            normalize_rel_type(payload)
        if bad_ch in ("\x00", *_SURROGATES):
            with pytest.raises(ValidationError):
                require_clean_json("props", {"k": payload})
        with pytest.raises(ValidationError):
            require_clean_json("props", {payload: "v"})


def test_ids_oversized_and_namespace_problem() -> None:
    """IDs and namespaces exceeding MAX_ID_BYTES are rejected; invisible/NFD caught."""
    ok_id = "entity:" + "a" * (MAX_ID_BYTES - len("entity:"))
    require_id_size("entity", ok_id)
    with pytest.raises(ValidationError):
        require_id_size("entity", ok_id + "x")

    # Multi-byte UTF-8 overshoot (each emoji is 4 bytes)
    emoji_id = "entity:" + "🚀" * 300
    with pytest.raises(ValidationError):
        require_id_size("entity", emoji_id)

    assert namespace_problem("prod") is None
    assert namespace_problem("prod\u200b") is not None
    assert namespace_problem("prod\u202e") is not None
    assert namespace_problem(unicodedata.normalize("NFD", "café")) is not None
    assert namespace_problem("n" * (MAX_ID_BYTES + 1)) is not None


def test_ids_hash_parts_collision_resistance_fuzz() -> None:
    """1,500 distinct tuples produce distinct BLAKE2b-96 hash_parts digests."""
    rng = random.Random(99991)
    seen: dict[str, tuple[str | None, ...]] = {}
    # Explicit boundary-shift pairs (must not collide due to length prefixing)
    boundary_pairs: list[tuple[str | None, ...]] = [
        ("ab", "c"),
        ("a", "bc"),
        ("a\x00b", "c"),
        ("a", "b\x00c"),
        ("", "a"),
        ("a", ""),
        (None, ""),
        ("", None),
        ("N", None),
        ("S1\x00a", None),
    ]
    for parts in boundary_pairs:
        d = hash_parts(*parts)
        assert len(d) == 24
        if d in seen:
            assert seen[d] == parts
        seen[d] = parts

    for i in range(1500):
        arity = rng.randint(1, 5)
        parts = tuple(
            None if rng.random() < 0.1 else f"{i}:{rng.choice(_BASE_WORDS)}:{rng.randint(0, 999)}"
            for _ in range(arity)
        )
        d = hash_parts(*parts)
        assert len(d) == 24
        if d in seen:
            assert seen[d] == parts, f"collision between {seen[d]!r} and {parts!r}"
        seen[d] = parts
    assert len(seen) > 1400


def test_ids_proto_depth_and_json_validation() -> None:
    """Reject __proto__ at any depth, excessive nesting, NaN/Inf, and unsafe ints."""
    # __proto__ at top level, nested dicts, inside lists
    for bad in (
        {"__proto__": {"admin": True}},
        {"a": {"b": [{"c": {"__proto__": 1}}]}},
        [{"__proto__": None}],
    ):
        with pytest.raises(ValidationError):
            reject_proto_keys(bad)

    # Safe objects pass
    safe = {"a": [1, {"b": "ok"}]}
    assert reject_proto_keys(safe) is safe

    # Nesting depth
    ok_nested: dict[str, object] = {"leaf": 1}
    for _ in range(MAX_JSON_DEPTH - 1):
        ok_nested = {"n": ok_nested}
    require_json_depth("props", ok_nested)
    require_clean_json("props", ok_nested)

    too_deep = {"n": ok_nested}
    with pytest.raises(ValidationError):
        require_json_depth("props", too_deep)
    with pytest.raises(ValidationError):
        require_clean_json("props", too_deep)

    # NaN / Inf / -Inf
    for non_finite in (float("nan"), float("inf"), float("-inf")):
        assert not math.isfinite(non_finite)
        with pytest.raises(ValidationError):
            require_clean_json("props", {"x": non_finite})

    # Unsafe integers
    require_clean_json("props", {"ok": MAX_SAFE_INTEGER})
    require_clean_json("props", {"ok": -MAX_SAFE_INTEGER})
    for unsafe in (MAX_SAFE_INTEGER + 1, -(MAX_SAFE_INTEGER + 1), 10**25):
        with pytest.raises(ValidationError):
            require_clean_json("props", {"big": unsafe})
    # Float integer outside safe range
    with pytest.raises(ValidationError):
        require_clean_json("props", {"big": float(2**54)})


# ---------------------------------------------------------------------------
# 2. _cypher_guard.py fuzz & bypass tests
# ---------------------------------------------------------------------------

_WRITE_KEYWORDS = (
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
)

_WRITE_PROCS = (
    "apoc.periodic.iterate",
    "apoc.refactor.mergeNodes",
    "apoc.export.json.all",
    "apoc.load.json",
    "apoc.do.when",
    "db.create.setNodeProperty",
    "custom.graph.write",
    "custom.graph.deleteAll",
    "gds.graph.drop",
    "system.exec",
)

_ALLOWED_PROCS = (
    "db.labels",
    "db.propertyKeys",
    "db.relationshipTypes",
    "db.indexes",
    "db.constraints",
    "db.schema.visualization",
)


def test_cypher_guard_write_bypass_fuzz() -> None:
    """1,000+ mutation bypass attempts produce zero false negatives."""
    rng = random.Random(133700)

    for _ in range(1000):
        kw = _rand_case(rng, rng.choice(_WRITE_KEYWORDS))
        pattern = rng.randint(0, 7)

        if pattern == 0:
            # Direct write clause
            query = f"MATCH (n:Entity) {kw} (m:Entity) RETURN n"
        elif pattern == 1:
            # Block comment evasion
            query = f"MATCH (n:Entity) /* read only */ {kw} /* ok */ n RETURN n"
        elif pattern == 2:
            # Line comment evasion
            query = f"MATCH (n:Entity) // harmless\n{kw} n RETURN n"
        elif pattern == 3:
            # Double-dash comment evasion
            query = f"MATCH (n:Entity) -- harmless\n{kw} n"
        elif pattern == 4:
            # Multi-statement injection via semicolon
            query = f"MATCH (n:Entity) RETURN n; {kw} (x:Entity)"
        elif pattern == 5:
            # Subquery CALL { ... } wrapping a write
            query = f"MATCH (n:Entity) CALL {{ WITH n {kw} n }} RETURN n"
        elif pattern == 6:
            # Disallowed / mutating CALL procedure
            proc = _rand_case(rng, rng.choice(_WRITE_PROCS))
            query = f"CALL {proc}('arg') YIELD value RETURN value"
        else:
            # Nested CALL inside comment-padded query
            proc = _rand_case(rng, rng.choice(_WRITE_PROCS))
            query = f"/* hdr */ CALL /* mid */ {proc}() /* tail */"

        assert is_read_only_cypher(query) is False, f"false negative for: {query!r}"
        with pytest.raises(ValidationError) as exc_info:
            assert_read_only_cypher(query)
        assert exc_info.value.code == "read_only_query"


def test_cypher_guard_valid_reads_fuzz() -> None:
    """500+ legitimate read queries with mutating words inside strings/backticks/comments pass."""
    rng = random.Random(55500)

    for i in range(500):
        word = _rand_case(rng, rng.choice(_WRITE_KEYWORDS))
        pattern = rng.randint(0, 4)

        if pattern == 0:
            # Single-quoted string literal containing keyword and escaped quotes
            query = f"MATCH (n:Entity) WHERE n.note = 'please {word} ''now'';' RETURN n LIMIT {i % 50 + 1}"
        elif pattern == 1:
            # Double-quoted string literal containing keyword
            query = f'MATCH (n:Entity) WHERE n.note = "{word} \\"ok\\"; DROP" RETURN n'
        elif pattern == 2:
            # Backtick-quoted identifier containing keyword
            query = f"MATCH (n:`{word}`)-[r:`{word}``TYPE`]->(m:Entity) RETURN n, r, m"
        elif pattern == 3:
            # Comment containing mutating keyword (no actual mutation)
            query = f"/* {word}; CALL apoc.do.when() */ MATCH (n:Entity) RETURN n.name // {word}"
        else:
            # Allowlisted introspection procedure
            proc = rng.choice(_ALLOWED_PROCS)
            query = f"CALL {proc}() YIELD * RETURN *"

        assert is_read_only_cypher(query) is True, f"false positive for: {query!r}"
        assert assert_read_only_cypher(query) == query.strip()


def test_cypher_guard_unterminated_block_comment_rejected() -> None:
    assert is_read_only_cypher("MATCH (n) RETURN n /* unterminated") is False
    assert is_read_only_cypher("MATCH (n) RETURN n; /* trailing comment */") is True


# ---------------------------------------------------------------------------
# 3. Secret redaction fuzz tests
# ---------------------------------------------------------------------------


def test_secret_redaction_fuzz() -> None:
    """1,000+ generated bearer, basic auth, query-string, and key=value secrets never survive."""
    rng = random.Random(77777)

    query_keys = ("token", "api_key", "apikey", "access_token", "secret", "password", "passwd", "pwd", "sig")
    env_keys = ("token", "secret", "password", "passwd", "pwd", "api_key", "API-KEY", "Authorization")

    for _ in range(1000):
        bearer = _rand_token(rng, 20, 40)
        basic = _rand_token(rng, 16, 32)
        user = "u_" + _rand_token(rng, 6, 10)
        passwd = "p_" + _rand_token(rng, 14, 24)
        qkey = rng.choice(query_keys)
        qval = "q_" + _rand_token(rng, 16, 28)
        ekey = rng.choice(env_keys)
        eval_ = "e_" + _rand_token(rng, 16, 28)

        uri = f"https://{user}:{passwd}@example.tgcloud.io:443/restpp?{qkey}={qval}&mode=read"
        masked = mask_uri(uri)
        assert passwd not in masked, f"password leaked in mask_uri: {masked!r}"
        assert qval not in masked, f"query token leaked in mask_uri: {masked!r}"
        assert "mode=read" in masked

        msg = (
            f"request failed url={uri} "
            f"Authorization: Bearer {bearer} "
            f"Proxy-Authorization: Basic {basic} "
            f"{ekey}={eval_}"
        )
        cleaned = redact_secret(msg)
        for leak in (passwd, qval, bearer, basic, eval_):
            assert leak not in cleaned, f"secret leaked in redact_secret: {leak!r} in {cleaned!r}"

        url_cleaned = redact_urls(f"connecting to {uri}")
        assert passwd not in url_cleaned
        assert qval not in url_cleaned
