"""Unit tests for contradiction handling ladder (off, warn, supersede, llm judge)."""

from __future__ import annotations

import asyncio
import sys
from pathlib import Path
from typing import Any

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from tigermem.contradiction import (
    RelationCertifiedError,
    RelationRecord,
    handle_contradiction,
)


class FakeContradictionJudge:
    def __init__(self, verdict: str, reason: str = "temporal change") -> None:
        self.verdict = verdict
        self.reason = reason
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
        return {"verdict": self.verdict, "reason": self.reason}


def test_off_and_warn_modes() -> None:
    existing = [
        RelationRecord(id="r1", from_id="person:alice", type="WORKS_AT", to_id="org:acme", event_time="2023-01-01")
    ]
    new_rel = RelationRecord(
        id="r2", from_id="person:alice", type="WORKS_AT", to_id="org:beta", event_time="2025-01-01"
    )

    off_res = asyncio.run(handle_contradiction(new_rel, existing, mode="off"))
    assert off_res.action == "none"
    assert not off_res.warnings

    warn_res = asyncio.run(handle_contradiction(new_rel, existing, mode="warn"))
    assert warn_res.action == "warn"
    assert len(warn_res.warnings) == 1
    assert warn_res.warnings[0].code == "contradiction_detected"
    assert existing[0].is_current is True


def test_supersede_mode_retires_old_version() -> None:
    old = RelationRecord(id="r1", from_id="person:alice", type="WORKS_AT", to_id="org:acme", event_time="2023-01-01")
    new_rel = RelationRecord(
        id="r2", from_id="person:alice", type="WORKS_AT", to_id="org:beta", event_time="2025-02-01"
    )

    res = asyncio.run(handle_contradiction(new_rel, [old], mode="supersede"))
    assert res.action == "supersede"
    assert res.superseded_ids == ["r1"]
    assert old.is_current is False
    assert old.valid_to == "2025-02-01"
    assert old.invalidated_by == "r2"


def test_certified_relation_blocks_auto_supersede() -> None:
    certified_old = RelationRecord(
        id="r_cert",
        from_id="person:alice",
        type="CEO_OF",
        to_id="org:acme",
        certified={"by": "board", "at": "2024-01-01"},
    )
    new_rel = RelationRecord(id="r2", from_id="person:alice", type="CEO_OF", to_id="org:beta")

    with pytest.raises(RelationCertifiedError) as exc_info:
        asyncio.run(handle_contradiction(new_rel, [certified_old], mode="supersede"))
    assert exc_info.value.code == "relation_certified"
    assert certified_old.is_current is True

    non_raising = asyncio.run(
        handle_contradiction(new_rel, [certified_old], mode="supersede", raise_on_certified=False)
    )
    assert non_raising.action == "blocked_certified"
    assert non_raising.blocked_certified_ids == ["r_cert"]


def test_llm_judge_bounded_to_one_call_per_rival_and_zero_for_unchanged() -> None:
    existing = [
        RelationRecord(id="r1", from_id="person:alice", type="WORKS_AT", to_id="org:acme"),
        RelationRecord(id="r2", from_id="person:alice", type="WORKS_AT", to_id="org:gamma"),
    ]
    judge = FakeContradictionJudge("supersede", "Alice changed employers")

    # Unchanged duplicate -> 0 LLM calls
    dup_rel = RelationRecord(id="r1_dup", from_id="person:alice", type="WORKS_AT", to_id="org:acme")
    dup_res = asyncio.run(handle_contradiction(dup_rel, existing, mode="llm", llm=judge))
    assert dup_res.action == "duplicate"
    assert dup_res.llm_calls == 0
    assert judge.calls == 0

    # Non-rival relation -> 0 LLM calls
    other_rel = RelationRecord(id="r_other", from_id="person:alice", type="FOUNDED", to_id="org:delta")
    other_res = asyncio.run(handle_contradiction(other_rel, existing, mode="llm", llm=judge))
    assert other_res.action == "none"
    assert other_res.llm_calls == 0
    assert judge.calls == 0

    # New rival relation with 2 rivals -> AT MOST 1 LLM call!
    rival_rel = RelationRecord(
        id="r3", from_id="person:alice", type="WORKS_AT", to_id="org:beta", event_time="2025-05-01"
    )
    rival_res = asyncio.run(handle_contradiction(rival_rel, existing, mode="llm", llm=judge))
    assert rival_res.action == "supersede"
    assert rival_res.llm_calls == 1
    assert judge.calls == 1
    assert set(rival_res.superseded_ids) == {"r1", "r2"}
