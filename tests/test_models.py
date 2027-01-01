from __future__ import annotations

import pytest
from pydantic import ValidationError as PydanticValidationError

from tigermem.errors import ValidationError
from tigermem.models import (
    AnswerabilityReport,
    CitationReport,
    ContextRecord,
    DecayResult,
    DecisionTrace,
    DecisionTraceInput,
    Entity,
    EntityInput,
    Evidence,
    GraphDiff,
    InsertResult,
    LLMConfig,
    MergeRecord,
    Page,
    Preference,
    PreferenceInput,
    PruneResult,
    QueryPlan,
    Relation,
    RelationInput,
    RetrievalResult,
    SourceDiff,
    TimelineEvent,
)


def test_core_domain_models_roundtrip() -> None:
    ev = Evidence(source_id="s1", source_version="sv:1", quote="hello", confidence=0.9)
    ent = Entity(id="person:ada", type="person", name="Ada", aliases=["Augusta"])
    rel = Relation(id="relation:1", from_entity="person:ada", type="BUILT", to_entity="tool:tg", evidence=[ev])
    pref = Preference(
        id="preference:1",
        subject_entity="person:ada",
        stance="preference",
        key="db",
        value_entity="tool:tg",
    )
    dec = DecisionTrace(id="decision:1", actor_entity="person:ada", title="Use TigerGraph", status="active")
    merge = MergeRecord(id="entitymerge:1", survivor_id="person:ada", absorbed_id="person:augusta")
    assert Entity.model_validate_json(ent.model_dump_json()) == ent
    assert Relation.model_validate_json(rel.model_dump_json()) == rel
    assert Preference.model_validate_json(pref.model_dump_json()) == pref
    assert DecisionTrace.model_validate_json(dec.model_dump_json()) == dec
    assert MergeRecord.model_validate_json(merge.model_dump_json()) == merge


def test_input_dtos_normalize_and_forbid_extra_keys() -> None:
    ent = EntityInput(type=" Person ", name="  Ada  ", properties={"role": "engineer"})
    assert ent.type == "Person"
    assert ent.name == "Ada"

    rel = RelationInput(
        from_entity={"id": "person:ada"},
        type="worksAt",
        to_entity="company:acme",
        event_time="2026-01-01T00:00:00Z",
    )
    assert rel.from_entity == "person:ada"
    assert rel.type == "WORKS_AT"
    assert rel.event_time is not None

    pref = PreferenceInput(subject_entity="person:ada", key="Theme", value_entity="theme:dark", strength=0.8)
    assert pref.stance == "preference"

    dec = DecisionTraceInput(title="Choose Savanna Cloud", alternative_entities=[{"id": "db:other"}])
    assert dec.alternative_entities == ["db:other"]

    with pytest.raises(PydanticValidationError):
        EntityInput(type="person", name="Ada", unknown_field=123)  # type: ignore[call-arg]

    with pytest.raises((ValidationError, PydanticValidationError)):
        EntityInput(type="person", name="Ada", properties={"__proto__": {}})


def test_result_diff_trust_and_maintenance_models() -> None:
    diff = GraphDiff(
        timeline=[TimelineEvent(change="entity_created", target_id="person:ada", summary="created")],
    )
    assert len(diff.timeline) == 1

    res = InsertResult(
        source_id="s1",
        source_version="sv:1",
        entities_created=1,
        source_diff=SourceDiff(kept=1, added=2, retired=0),
        tiers={"extraction": "regex"},
    )
    assert res.source_diff and res.source_diff.added == 2

    ret = RetrievalResult(
        query="who built it?",
        records=[ContextRecord(id="r1", kind="relation", text="Ada built it", score=0.95)],
        tiers={"seeds": "bm25", "traversal": "bfs", "rerank": "off"},
    )
    assert ret.records[0].kind == "relation"

    cit = CitationReport(supported=True, total_sentences=2, cited_sentences=2)
    ans = AnswerabilityReport(answerable=True, question="Q?", connected=True)
    assert cit.supported and ans.answerable

    page = Page[Entity](items=[Entity(id="person:ada", type="person", name="Ada")], total=1)
    assert len(page.items) == 1

    assert DecayResult(dry_run=True, updated_entities=2).dry_run is True
    assert PruneResult(dry_run=True, total_entities=5).total_entities == 5

    plan = QueryPlan(limit=50)
    assert plan.limit == 50

    cfg = LLMConfig(provider="openai", model="gpt-4o-mini")
    assert cfg.concurrency == 4
