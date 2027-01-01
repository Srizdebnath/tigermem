from __future__ import annotations

import math

import pytest

from tigermem.errors import ValidationError
from tigermem.ids import (
    MAX_ID_BYTES,
    MAX_JSON_DEPTH,
    RESERVED_ID_PREFIXES,
    canonical_entity_id,
    chunk_id,
    clean_name,
    content_hash,
    decision_id,
    embedding_id,
    embedding_key,
    entity_id,
    entity_merge_id,
    evidence_id,
    fold_name,
    hash_parts,
    merge_entry_id,
    namespace_problem,
    normalize_rel_type,
    normalize_source_text,
    normalize_text,
    preference_id,
    profile_id,
    quote_label,
    reject_proto_keys,
    relation_id,
    require_clean_json,
    require_identifier,
    require_json_depth,
    require_namespace,
    slug,
    source_node_id,
    source_version_id,
    step_id,
    text_version_id,
    tombstone_id,
    trace_of_step,
)


def test_unicode_hygiene_and_source_normalization() -> None:
    nfd = "Cafe\u0301"
    nfc = "Café"
    assert normalize_text(nfd) == nfc
    assert clean_name("  \u200bHello\ufeff World  ") == "Hello World"
    assert normalize_source_text("\ufeffline1\r\nline2\rline3") == "line1\nline2\nline3"
    assert fold_name("İSTANBUL") == "istanbul"
    assert slug("  Hello   World  ") == "hello-world"


def test_entity_id_org_suffix_and_symbols() -> None:
    assert entity_id("Company", "The Acme Corp.") == "company:acme"
    assert entity_id("organization", "Acme, Inc.") == "organization:acme"
    assert entity_id("company", "Ferrari S.p.A.") == "company:ferrari"
    assert entity_id("company", "Day Spa") == "company:day-spa"
    assert entity_id("company", "O'Reilly Media LLC") == "company:oreilly-media"
    assert entity_id("company", "Beta S.A.") == "company:beta"
    assert entity_id("language", "C++") == "language:c-plus-plus"
    assert entity_id("language", "C#") == "language:c-sharp"
    assert entity_id("language", "C") == "language:c"
    assert entity_id("framework", ".NET") == "framework:dot-net"
    assert entity_id("framework", "NET") == "framework:net"

    with pytest.raises(ValidationError):
        entity_id("foo:bar", "baz")


def test_canonical_entity_id_and_rel_type() -> None:
    assert canonical_entity_id("Person:Ada Lovelace") == "person:ada-lovelace"
    with pytest.raises(ValidationError):
        canonical_entity_id("nocolon")
    with pytest.raises(ValidationError):
        canonical_entity_id(":noname")

    assert normalize_rel_type("worksAt") == "WORKS_AT"
    assert normalize_rel_type("works at") == "WORKS_AT"
    assert normalize_rel_type("v2Api") == "V2_API"
    with pytest.raises(ValidationError):
        normalize_rel_type("!!!")


def test_hash_and_derived_ids_deterministic_and_collision_free() -> None:
    h1 = hash_parts("a", "bc")
    h2 = hash_parts("ab", "c")
    h3 = hash_parts(None, "")
    h4 = hash_parts("", "")
    assert len(h1) == 24
    assert h1 != h2
    assert h3 != h4

    assert len(content_hash(b"hello")) == 24
    rid = relation_id("person:ada", "builtWith", "tool:tigermem")
    assert rid.startswith("relation:") and len(rid.split(":")[1]) == 24
    assert rid == relation_id("Person:Ada", "BUILT_WITH", "Tool:TigerMem")

    pid = preference_id("person:ada", "preference", "Editor", "tool:vim")
    assert pid.startswith("preference:")
    assert pid == preference_id("person:ada", "preference", "editor", "tool:vim")

    did = decision_id("person:ada", "Use TigerGraph")
    assert did.startswith("decision:")
    assert decision_id(None, "Use TigerGraph") != did

    assert profile_id("Person:Ada") == "profile:person:ada"
    assert source_node_id("doc-1") == "source:doc-1"
    sv = source_version_id("doc-1", "abc")
    assert sv.startswith("sv:")
    assert text_version_id("doc-1", "hello") != text_version_id("doc-1", "hello", (512, 64))
    assert chunk_id(sv, 3) == f"{sv}:chunk:3"
    assert evidence_id("e:1", "doc-1", sv, None, "quote", 0, 5).startswith("evidence:")
    assert entity_merge_id("a:1", "a:2").startswith("entitymerge:")
    assert tombstone_id("entity", "a:1", "2027-01-01T00:00:00Z").startswith("tombstone:")
    assert embedding_id("person:ada") == "entityembedding:person:ada"
    assert len(embedding_key("model-x", "hello")) == 24
    assert merge_entry_id("m1", "rewrite", 0) == "m1:rewrite:0"
    sid = step_id("decision:abc", 2)
    assert sid == "decisionstep:decision:abc:step:2"
    assert trace_of_step(sid) == "decision:abc"
    assert "relation" in RESERVED_ID_PREFIXES


def test_json_hygiene_and_namespace_guards() -> None:
    with pytest.raises(ValidationError):
        reject_proto_keys({"nested": [{"__proto__": {}}]})

    deep: object = 1
    for _ in range(MAX_JSON_DEPTH + 2):
        deep = {"a": deep}
    with pytest.raises(ValidationError):
        require_json_depth("props", deep)

    require_clean_json("props", {"ok": [1, True, None, "text"]})
    with pytest.raises(ValidationError):
        require_clean_json("props", {"bad": math.nan})
    with pytest.raises(ValidationError):
        require_clean_json("props", {"big": 2**53 + 1})
    with pytest.raises(ValidationError):
        require_clean_json("props", {"nul": "a\x00b"})

    require_namespace("acme-prod")
    assert namespace_problem("acme-prod") is None
    assert namespace_problem("Cafe\u0301") is not None
    assert namespace_problem("a\u200bb") is not None
    assert namespace_problem("x" * (MAX_ID_BYTES + 1)) is not None

    assert quote_label("Simple_Name") == "Simple_Name"
    assert quote_label("has `tick`") == "`has ``tick```"
    assert require_identifier("ok_1") == "ok_1"
    with pytest.raises(ValidationError):
        require_identifier("bad-key")
