"""Contradiction handling ladder: off, warn, supersede, and bounded LLM judge.

Guarantees:
- Certified relations block automatic overwrite/retirement with ``relation_certified``.
- LLM judge mode makes at most **1 LLM call per new rival relation** and **0 calls**
  for unchanged or non-rival relations.
"""

from __future__ import annotations

import json
import re
from collections.abc import Collection, Sequence
from dataclasses import dataclass, field
from typing import Any, Literal

from tigermem.extraction.llm_extractor import LLMClient, map_llm_error

ContradictionMode = Literal["off", "warn", "supersede", "llm"]

_JSON_FENCE_RE = re.compile(r"```(?:json)?\s*([\s\S]*?)```", re.IGNORECASE)


class RelationCertifiedError(RuntimeError):
    """Raised when attempting to automatically overwrite/retire a certified relation."""

    def __init__(
        self,
        message: str,
        *,
        code: str = "relation_certified",
        field: str | None = None,
        hint: str | None = None,
        retryable: bool = False,
    ) -> None:
        super().__init__(message)
        self.code = code
        self.field = field
        self.hint = hint
        self.retryable = retryable


@dataclass(frozen=True)
class InsertWarning:
    """Non-fatal warning emitted during ingestion or contradiction checking."""

    code: str
    message: str
    field: str | None = None
    hint: str | None = None


@dataclass
class RelationRecord:
    """Minimal relation record used for contradiction evaluation."""

    id: str
    from_id: str
    type: str
    to_id: str
    event_time: str | None = None
    valid_to: str | None = None
    is_current: bool = True
    certified: Any = None
    invalidated_by: str | None = None
    properties: dict[str, Any] = field(default_factory=dict)


@dataclass
class ContradictionResult:
    """Result of evaluating a new relation against existing current relations."""

    action: Literal["none", "duplicate", "warn", "supersede", "coexist", "blocked_certified"] = "none"
    warnings: list[InsertWarning] = field(default_factory=list)
    superseded_ids: list[str] = field(default_factory=list)
    blocked_certified_ids: list[str] = field(default_factory=list)
    llm_calls: int = 0
    tier_used: ContradictionMode = "warn"


def _parse_judge_verdict(raw: Any) -> tuple[str, str]:
    if isinstance(raw, dict):
        data = raw
    elif isinstance(raw, str):
        text = raw.strip()
        fence = _JSON_FENCE_RE.search(text)
        if fence:
            text = fence.group(1).strip()
        try:
            data = json.loads(text)
        except json.JSONDecodeError:
            return "coexist", "unparseable_judge_verdict"
        if not isinstance(data, dict):
            return "coexist", "invalid_judge_verdict"
    else:
        return "coexist", "invalid_judge_verdict"

    verdict = str(data.get("verdict") or "coexist").strip().lower()
    if verdict not in ("supersede", "contradicts", "coexist", "duplicate"):
        verdict = "coexist"
    reason = str(data.get("reason") or verdict)
    return verdict, reason


def find_rivals(
    new_rel: RelationRecord,
    existing: Sequence[RelationRecord],
    *,
    single_value_types: Collection[str] | None = None,
) -> tuple[bool, list[RelationRecord]]:
    """Classify ``new_rel`` against ``existing`` current relations.

    Returns ``(is_unchanged_duplicate, rivals)``.
    """
    norm_type = new_rel.type.strip().upper()
    enforce_single = single_value_types is None or norm_type in {t.strip().upper() for t in single_value_types}
    rivals: list[RelationRecord] = []

    for ex in existing:
        if not ex.is_current:
            continue
        if ex.from_id != new_rel.from_id:
            continue
        if ex.type.strip().upper() != norm_type:
            continue
        if ex.to_id == new_rel.to_id:
            return True, []
        if enforce_single:
            rivals.append(ex)

    return False, rivals


async def handle_contradiction(
    new_rel: RelationRecord,
    existing: Sequence[RelationRecord],
    *,
    mode: ContradictionMode = "warn",
    single_value_types: Collection[str] | None = None,
    llm: LLMClient | None = None,
    raise_on_certified: bool = True,
) -> ContradictionResult:
    """Evaluate contradictions for a single new relation.

    In ``llm`` mode, at most **1** LLM call is made per new rival relation
    (and **0** calls when unchanged/duplicate or when there are no rivals).
    """
    if mode not in ("off", "warn", "supersede", "llm"):
        raise ValueError(f"Unsupported contradiction mode: {mode!r}.")

    result = ContradictionResult(tier_used=mode)
    if mode == "off":
        result.action = "none"
        return result

    is_dup, rivals = find_rivals(new_rel, existing, single_value_types=single_value_types)
    if is_dup:
        result.action = "duplicate"
        return result

    if not rivals:
        result.action = "none"
        return result

    if mode == "warn":
        result.action = "warn"
        for rival in rivals:
            result.warnings.append(
                InsertWarning(
                    code="contradiction_detected",
                    field=rival.id,
                    message=(
                        f"New relation ({new_rel.from_id}, {new_rel.type}, {new_rel.to_id}) "
                        f"rivals existing ({rival.from_id}, {rival.type}, {rival.to_id})."
                    ),
                    hint="Use contradiction='supersede' or explicitly end/update the old relation.",
                )
            )
        return result

    # Determine whether to supersede each rival
    should_supersede = mode == "supersede"
    if mode == "llm":
        if llm is None:
            result.action = "warn"
            result.warnings.append(
                InsertWarning(
                    code="llm_unavailable",
                    field="contradiction",
                    message="LLM judge requested without an LLMClient; falling back to warn.",
                    hint="Pass llm= to enable contradiction='llm'.",
                )
            )
            return result

        # Strictly bounded: AT MOST 1 LLM call per new rival relation.
        rival_summaries = "\n".join(
            f"- id={r.id}: ({r.from_id}) -[{r.type}]-> ({r.to_id}) "
            f"event_time={r.event_time!r} certified={bool(r.certified)}"
            for r in rivals
        )
        prompt = (
            "Judge whether the new relation contradicts/supersedes the existing rival relation(s) "
            "or can coexist with them.\n"
            f"New relation: ({new_rel.from_id}) -[{new_rel.type}]-> ({new_rel.to_id}) "
            f"event_time={new_rel.event_time!r}\n"
            f"Existing rival relation(s):\n{rival_summaries}\n"
            'Reply as strict JSON: {"verdict": "supersede"|"contradicts"|"coexist"|"duplicate", "reason": str}.'
        )
        result.llm_calls = 1
        try:
            raw = await llm.complete(
                prompt,
                system="You are a temporal knowledge-graph contradiction judge.",
                schema={
                    "type": "object",
                    "properties": {
                        "verdict": {"type": "string", "enum": ["supersede", "contradicts", "coexist", "duplicate"]},
                        "reason": {"type": "string"},
                    },
                    "required": ["verdict"],
                },
                temperature=0.0,
            )
        except Exception as exc:
            raise map_llm_error(exc) from exc

        verdict, reason = _parse_judge_verdict(raw)
        if verdict == "duplicate":
            result.action = "duplicate"
            return result
        if verdict == "coexist":
            result.action = "coexist"
            return result
        should_supersede = True
        result.warnings.append(
            InsertWarning(
                code="contradiction_judged",
                field=new_rel.id,
                message=f"LLM judge verdict '{verdict}': {reason}",
            )
        )

    if should_supersede:
        for rival in rivals:
            if rival.certified:
                result.blocked_certified_ids.append(rival.id)
                msg = (
                    f"Cannot supersede certified relation '{rival.id}' ({rival.from_id}, {rival.type}, {rival.to_id})."
                )
                if raise_on_certified:
                    raise RelationCertifiedError(
                        msg,
                        code="relation_certified",
                        field=rival.id,
                        hint="Uncertify or explicitly update/correct the relation before replacing it.",
                        retryable=False,
                    )
                result.warnings.append(
                    InsertWarning(
                        code="relation_certified",
                        field=rival.id,
                        message=msg,
                        hint="Certified relations are protected from automatic superseding.",
                    )
                )
                continue
            rival.is_current = False
            rival.valid_to = new_rel.event_time
            rival.invalidated_by = new_rel.id
            result.superseded_ids.append(rival.id)

        if result.blocked_certified_ids and not result.superseded_ids:
            result.action = "blocked_certified"
        else:
            result.action = "supersede"

    return result
