"""Unit tests for entity resolution ladder (exact, default, fuzzy, llm)."""

from __future__ import annotations

import asyncio
import sys
from pathlib import Path
from typing import Any

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from tigermem.resolution import (
    EntityCandidate,
    ResolutionConflictError,
    canonical_name,
    levenshtein_similarity,
    resolve_entities,
)


class FakeJudgeLLM:
    def __init__(self, reply: dict[str, Any]) -> None:
        self.reply = reply
        self.calls = 0

    async def complete(
        self,
        prompt: str,
        *,
        system: str | None = None,
        schema: dict[str, Any] | None = None,
        temperature: float = 0.0,
    ) -> Any:
        self.calls += 1
        return self.reply


def test_canonical_name_org_suffix_and_symbols() -> None:
    assert canonical_name("Acme Inc.", "Organization") == "acme"
    assert canonical_name("Acme Corporation", "Organization") == "acme"
    assert canonical_name("C++", "Technology") == "c_plus_plus"
    assert canonical_name("C#", "Technology") == "c_sharp"
    assert canonical_name(".NET", "Technology") == "dot_net"


def test_exact_and_default_tiers() -> None:
    existing = [EntityCandidate(id="org:acme", name="Acme Inc.", type="Organization")]
    candidates = [
        EntityCandidate(id="org:acme_corp", name="Acme Corporation", type="Organization"),
    ]

    exact_res = asyncio.run(resolve_entities(candidates, existing, tier="exact"))
    assert exact_res.resolved_id_map["org:acme_corp"] == "org:acme_corp"

    default_res = asyncio.run(resolve_entities(candidates, existing, tier="default"))
    assert default_res.resolved_id_map["org:acme_corp"] == "org:acme"
    assert default_res.matches[0].tier == "default"


def test_fuzzy_tier_threshold_and_max_comparisons() -> None:
    existing = [
        EntityCandidate(id="person:jonathan", name="Jonathan Smith", type="Person"),
        EntityCandidate(id="person:zoe", name="Zoe Adams", type="Person"),
    ]
    candidates = [EntityCandidate(id="person:johnathan", name="Johnathan Smith", type="Person")]

    sim = levenshtein_similarity("johnathan smith", "jonathan smith")
    assert sim >= 0.85

    res = asyncio.run(resolve_entities(candidates, existing, tier="fuzzy", threshold=0.85))
    assert res.resolved_id_map["person:johnathan"] == "person:jonathan"
    assert res.matches[0].tier == "fuzzy"
    assert res.comparisons >= 1

    # max_comparisons=0 stops immediately and marks truncated=True
    capped = asyncio.run(resolve_entities(candidates, existing, tier="fuzzy", threshold=0.85, max_comparisons=0))
    assert capped.truncated is True
    assert capped.comparisons == 0


def test_llm_tier_only_calls_on_undecided_candidates() -> None:
    existing = [
        EntityCandidate(id="org:acme", name="Acme", type="Organization"),
        EntityCandidate(id="org:international_biz", name="International Business", type="Organization"),
    ]
    # Exact/default match for Acme must NOT invoke LLM
    exact_cand = [EntityCandidate(id="org:acme_inc", name="Acme Inc.", type="Organization")]
    llm = FakeJudgeLLM({"same_entity": True, "confidence": 0.9, "reason": "abbreviation"})
    res_exact = asyncio.run(resolve_entities(exact_cand, existing, tier="llm", llm=llm))
    assert res_exact.resolved_id_map["org:acme_inc"] == "org:acme"
    assert llm.calls == 0

    # Undecided candidate invokes LLM once
    undecided_cand = [EntityCandidate(id="org:intl_biz", name="Intl. Business", type="Organization")]
    res_llm = asyncio.run(
        resolve_entities(undecided_cand, existing, tier="llm", threshold=0.95, llm_floor=0.5, llm=llm)
    )
    assert res_llm.resolved_id_map["org:intl_biz"] == "org:international_biz"
    assert llm.calls == 1


def test_external_id_conflict_blocks_merge() -> None:
    existing = [
        EntityCandidate(id="org:acme", name="Acme Inc.", type="Organization", external_ids={"lei": "1111"}),
    ]
    cand = [
        EntityCandidate(id="org:acme_2", name="Acme Corp", type="Organization", external_ids={"lei": "2222"}),
    ]
    with pytest.raises(ResolutionConflictError) as exc_info:
        asyncio.run(resolve_entities(cand, existing, tier="default", raise_on_conflict=True))
    assert exc_info.value.code == "external_id_conflict"
    assert exc_info.value.field == "external_ids.lei"
