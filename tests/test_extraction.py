"""Unit tests for chunking, regex, spaCy, LLM extractors, and insert namespace."""

from __future__ import annotations

import asyncio
import json
import sys
from collections.abc import Sequence
from pathlib import Path
from typing import Any

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from tigermem.contradiction import RelationRecord
from tigermem.extraction import (
    Chunk,
    LLMExtractionError,
    LLMExtractor,
    PromptTemplate,
    SpacyExtractor,
    chunk_text,
    extract_dates,
    extract_with_regex,
    map_llm_error,
    normalize_source_text,
    verify_quote_offset,
)
from tigermem.extraction.spacy_extractor import SpacyExtractionError, is_spacy_available
from tigermem.insert import InsertNamespace, resolve_insert_tiers
from tigermem.resolution import EntityCandidate


class FakeLLMClient:
    """Deterministic fake LLMClient for testing without paid API calls."""

    def __init__(self, responses: dict[str, Any] | list[Any] | Exception) -> None:
        self.responses = responses
        self.calls: list[dict[str, Any]] = []

    async def complete(
        self,
        prompt: str,
        *,
        system: str | None = None,
        schema: dict[str, Any] | None = None,
        temperature: float = 0.0,
    ) -> Any:
        self.calls.append({"prompt": prompt, "system": system, "schema": schema, "temperature": temperature})
        if isinstance(self.responses, Exception):
            raise self.responses
        if isinstance(self.responses, list):
            return self.responses[min(len(self.calls) - 1, len(self.responses) - 1)]
        required = (schema or {}).get("required", [])
        key = required[0] if required else ""
        return self.responses.get(key, {key: []})


class MemoryInsertBackend:
    """Minimal in-memory InsertBackend used solely inside tests."""

    def __init__(self) -> None:
        self.source_versions: dict[tuple[str, str], list[str]] = {}
        self.entities: dict[str, dict[str, Any]] = {}
        self.relations: dict[str, dict[str, Any]] = {}
        self.preferences: dict[str, dict[str, Any]] = {}
        self.decisions: dict[str, dict[str, Any]] = {}
        self.evidence: list[dict[str, Any]] = []
        self.retired_facts: list[str] = []

    async def has_source_version(self, source_id: str, source_version_id: str) -> bool:
        return (source_id, source_version_id) in self.source_versions

    async def list_entities(self) -> list[EntityCandidate]:
        return [
            EntityCandidate(
                id=e["id"],
                name=e["name"],
                type=e["type"],
                aliases=tuple(e.get("aliases", ())),
                external_ids=dict(e.get("external_ids", {})),
            )
            for e in self.entities.values()
        ]

    async def upsert_entity(self, record: dict[str, Any]) -> str:
        self.entities[record["id"]] = dict(record)
        return record["id"]

    async def list_current_relations(self) -> list[RelationRecord]:
        return [
            RelationRecord(
                id=r["id"],
                from_id=r["from_id"],
                type=r["type"],
                to_id=r["to_id"],
                event_time=r.get("event_time"),
                is_current=bool(r.get("is_current", True)),
                certified=r.get("certified"),
                properties=dict(r.get("properties", {})),
            )
            for r in self.relations.values()
            if r.get("is_current", True)
        ]

    async def upsert_relation(self, record: dict[str, Any]) -> str:
        self.relations[record["id"]] = dict(record)
        return record["id"]

    async def retire_relation(self, relation_id: str, *, valid_to: str | None, invalidated_by: str | None) -> None:
        if relation_id in self.relations:
            self.relations[relation_id]["is_current"] = False
            self.relations[relation_id]["valid_to"] = valid_to
            self.relations[relation_id]["invalidated_by"] = invalidated_by

    async def upsert_preference(self, record: dict[str, Any]) -> str:
        self.preferences[record["id"]] = dict(record)
        return record["id"]

    async def upsert_decision(self, record: dict[str, Any]) -> str:
        self.decisions[record["id"]] = dict(record)
        return record["id"]

    async def record_source_version(
        self,
        source_id: str,
        source_version_id: str,
        *,
        chunks: Sequence[Chunk],
        fact_ids: Sequence[str],
    ) -> None:
        self.source_versions[(source_id, source_version_id)] = list(fact_ids)

    async def list_facts_for_other_versions(self, source_id: str, keep_version_id: str) -> set[str]:
        out: set[str] = set()
        for (sid, svid), fids in self.source_versions.items():
            if sid == source_id and svid != keep_version_id:
                out.update(fids)
        return out

    async def retire_fact(self, fact_id: str, *, source_id: str) -> None:
        self.retired_facts.append(fact_id)
        if fact_id in self.relations:
            self.relations[fact_id]["is_current"] = False

    async def record_evidence(self, record: dict[str, Any]) -> None:
        self.evidence.append(record)


def test_normalize_source_text() -> None:
    raw = "\ufeffLine 1\r\nLine 2\rLine 3\n"
    assert normalize_source_text(raw) == "Line 1\nLine 2\nLine 3\n"


def test_chunk_text_tokens_overlap_and_exact_offsets() -> None:
    text = " ".join(f"word{i}" for i in range(25))
    chunks = chunk_text(text, mode="tokens", max_tokens=10, overlap_tokens=3)
    assert len(chunks) >= 3
    for ch in chunks:
        assert verify_quote_offset(text, ch.text, ch.start_offset, ch.end_offset)
    # Overlap guarantees shared token between chunk 0 and chunk 1
    assert "word7" in chunks[0].text and "word7" in chunks[1].text


def test_chunk_text_chars_mode() -> None:
    text = "Alpha beta gamma delta epsilon zeta eta theta iota kappa"
    chunks = chunk_text(text, mode="chars", max_chars=22, overlap_chars=5)
    assert len(chunks) >= 2
    for ch in chunks:
        assert verify_quote_offset(text, ch.text, ch.start_offset, ch.end_offset)


def test_chunk_text_markdown_breadcrumbs_and_fences() -> None:
    md = (
        "# Architecture\n"
        "Overview of TigerMem.\n"
        "```bash\n"
        "# this is a comment, not a heading\n"
        "echo hi\n"
        "```\n"
        "## Storage\n"
        "Uses TMNode and TMEdge.\n"
        "### Savanna\n"
        "Runs over HTTPS.\n"
    )
    chunks = chunk_text(md, mode="markdown", max_tokens=64, overlap_tokens=8)
    sections = [c.section for c in chunks]
    assert "Architecture" in sections
    assert "Architecture > Storage" in sections
    assert "Architecture > Storage > Savanna" in sections
    for ch in chunks:
        assert verify_quote_offset(md, ch.text, ch.start_offset, ch.end_offset)


def test_regex_extractor_entities_relations_preferences_decisions_dates() -> None:
    text = (
        "Alice works at Acme Inc. since January 15, 2025. "
        "Bob founded Hydra Labs using C++ and TigerGraph. "
        "Alice prefers PostgreSQL over MySQL. "
        "Charlie decided to migrate the cache on 2025-03-01.\n"
        "Decision: Adopt fixed generic schema\n"
    )
    bundle = extract_with_regex(text)
    assert bundle.tier == "regex"
    ent_names = {e.name for e in bundle.entities}
    assert "Acme Inc" in ent_names
    assert "C++" in ent_names
    assert "TigerGraph" in ent_names

    rel_triples = {(r.from_name, r.type, r.to_name) for r in bundle.relations}
    assert any(t == ("Alice", "WORKS_AT", "Acme Inc") for t in rel_triples)
    assert any(t == ("Bob", "FOUNDED", "Hydra Labs") for t in rel_triples)

    assert len(bundle.preferences) >= 1
    assert bundle.preferences[0].stance == "prefer"
    assert len(bundle.decisions) >= 2

    dates = extract_dates(text)
    norm_dates = {d.normalized for d in dates}
    assert "2025-01-15" in norm_dates
    assert "2025-03-01" in norm_dates


def test_spacy_missing_package_error() -> None:
    if is_spacy_available():
        pytest.skip("spacy is installed in this environment")
    ext = SpacyExtractor()
    with pytest.raises(SpacyExtractionError) as exc_info:
        ext.extract("Alice works at Acme Inc.")
    assert exc_info.value.code == "missing_package"
    assert exc_info.value.retryable is False


def test_llm_extractor_structured_and_custom_instructions() -> None:
    text = "Ada created the Analytical Engine in 1843. Ada prefers rigorous math."
    fake = FakeLLMClient(
        {
            "entities": json.dumps(
                {
                    "entities": [
                        {"name": "Ada", "type": "Person", "quote": "Ada", "confidence": 0.95},
                        {"name": "Analytical Engine", "type": "System", "quote": "Analytical Engine"},
                    ]
                }
            ),
            "relations": {
                "relations": [
                    {
                        "from_name": "Ada",
                        "type": "created",
                        "to_name": "Analytical Engine",
                        "from_type": "Person",
                        "to_type": "System",
                        "event_time": "1843-01-01",
                        "quote": "Ada created the Analytical Engine",
                    }
                ]
            },
            "preferences": {
                "preferences": [
                    {
                        "subject_name": "Ada",
                        "stance": "prefer",
                        "key": "style",
                        "value": "rigorous math",
                        "quote": "Ada prefers rigorous math",
                    }
                ]
            },
            "decisions": {"decisions": []},
        }
    )
    extractor = LLMExtractor(
        fake,
        instructions="Always use canonical person names.",
        prompts={"entities": PromptTemplate(system="SYS", user="{instructions}\n{text}")},
    )
    bundle, calls = asyncio.run(extractor.extract(text))
    assert calls == 4
    assert len(bundle.entities) == 2
    assert bundle.relations[0].type == "CREATED"
    assert verify_quote_offset(
        text, bundle.relations[0].quote, bundle.relations[0].start_offset, bundle.relations[0].end_offset
    )
    assert "Always use canonical person names." in fake.calls[0]["prompt"]


def test_llm_error_mapping_and_secret_redaction() -> None:
    class RateLimitErr(Exception):
        status_code = 429

    class AuthErr(Exception):
        status_code = 401

    class NotFoundErr(Exception):
        status_code = 404

    e1 = map_llm_error(RateLimitErr("Rate limit exceeded"))
    assert e1.code == "llm_rate_limited" and e1.retryable is True

    e2 = map_llm_error(AuthErr("Unauthorized Bearer sk-abc1234567890123456"))
    assert e2.code == "llm_auth_failed" and e2.retryable is False
    assert "sk-abc1234567890123456" not in str(e2)
    assert "[REDACTED]" in str(e2)

    e3 = map_llm_error(NotFoundErr("Model not found: gpt-missing"))
    assert e3.code == "llm_model_not_found" and e3.retryable is False

    bad_client = FakeLLMClient(["not valid json at all {{{"])
    with pytest.raises(LLMExtractionError) as exc_info:
        asyncio.run(LLMExtractor(bad_client).extract("hello", passes=("entities",)))
    assert exc_info.value.code == "invalid_llm_output"


def test_insert_tiers_balanced_free_and_llm_only_escalates_extraction() -> None:
    tiers_default = resolve_insert_tiers()
    assert tiers_default["extraction"] in ("regex", "spacy")
    assert tiers_default["resolution"] == "default"
    assert tiers_default["contradiction"] == "warn"

    tiers_with_llm = resolve_insert_tiers(llm_provided=True)
    assert tiers_with_llm["extraction"] == "llm"
    assert tiers_with_llm["resolution"] == "default"
    assert tiers_with_llm["contradiction"] == "warn"

    tiers_clamped = resolve_insert_tiers(extraction="llm", resolution="llm", contradiction="llm", max_tier="balanced")
    assert tiers_clamped["extraction"] == "spacy"
    assert tiers_clamped["resolution"] == "fuzzy"
    assert tiers_clamped["contradiction"] == "supersede"


def test_insert_text_skip_unchanged_and_replace_source() -> None:
    backend = MemoryInsertBackend()
    insert = InsertNamespace(backend)

    res1 = asyncio.run(
        insert.text(
            "Alice works at Acme Inc.\n",
            source_id="doc-1",
            extraction="regex",
        )
    )
    assert not res1.skipped
    assert res1.tiers["extraction"] == "regex"
    assert res1.relations_upserted >= 1

    # Identical content with CRLF line endings hashes identically -> skipped!
    res_dup = asyncio.run(
        insert.text(
            "Alice works at Acme Inc.\r\n",
            source_id="doc-1",
            extraction="regex",
        )
    )
    assert res_dup.skipped is True

    # force=True bypasses content-hash skip
    res_forced = asyncio.run(
        insert.text(
            "Alice works at Acme Inc.\n",
            source_id="doc-1",
            extraction="regex",
            force=True,
        )
    )
    assert res_forced.skipped is False

    # replace_source retires facts only stated by older versions
    res_replaced = asyncio.run(
        insert.text(
            "Bob founded Hydra Labs.\n",
            source_id="doc-1",
            extraction="regex",
            replace_source=True,
        )
    )
    assert res_replaced.source_diff is not None
    assert len(res_replaced.source_diff.retired) >= 1
    assert len(res_replaced.source_diff.added) >= 1


def test_insert_facts_with_placeholders() -> None:
    backend = MemoryInsertBackend()
    insert = InsertNamespace(backend)

    res = asyncio.run(
        insert.facts(
            relations=[{"from_id": "person:alice", "type": "USES", "to_id": "tech:tigergraph"}],
            placeholders=True,
            source_id="manual",
        )
    )
    assert res.relations_upserted == 1
    assert res.entities_upserted == 2
    assert backend.entities["person:alice"]["placeholder"] is True
    assert backend.entities["tech:tigergraph"]["placeholder"] is True
