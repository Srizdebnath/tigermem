"""Entity resolution ladder: exact, default, fuzzy, and LLM SameEntity judge.

Strictly protects ``external_ids``: two records with conflicting values for the
same external ID key are never merged and raise ``ResolutionConflictError``.
"""

from __future__ import annotations

import json
import re
import unicodedata
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field
from typing import Any, Literal

from tigermem.extraction.llm_extractor import LLMClient, map_llm_error

ResolutionTier = Literal["exact", "default", "fuzzy", "llm"]

_ORG_TYPES = frozenset({"organization", "org", "company", "corporation", "corp", "vendor", "institution"})
_ORG_SUFFIXES = frozenset(
    {
        "inc",
        "incorporated",
        "llc",
        "ltd",
        "limited",
        "corp",
        "corporation",
        "co",
        "gmbh",
        "plc",
        "sa",
        "sarl",
        "ag",
        "bv",
        "nv",
        "pty",
    }
)
_SYMBOL_SPELLING: dict[str, str] = {
    "c++": "c_plus_plus",
    "c#": "c_sharp",
    "f#": "f_sharp",
    ".net": "dot_net",
    "asp.net": "asp_dot_net",
}
_JSON_FENCE_RE = re.compile(r"```(?:json)?\s*([\s\S]*?)```", re.IGNORECASE)


class ResolutionConflictError(RuntimeError):
    """Raised when two entity records conflict on an ``external_ids`` entry."""

    def __init__(
        self,
        message: str,
        *,
        code: str = "external_id_conflict",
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
class EntityCandidate:
    """Minimal entity representation consumed by the resolution ladder."""

    id: str
    name: str
    type: str = "Entity"
    aliases: tuple[str, ...] = ()
    external_ids: dict[str, str] = field(default_factory=dict)


@dataclass(frozen=True)
class ResolutionMatch:
    """Records a resolved pair mapping ``candidate_id`` -> ``target_id``."""

    candidate_id: str
    target_id: str
    tier: ResolutionTier
    score: float
    reason: str


@dataclass
class ResolutionResult:
    """Output of running :func:`resolve_entities`."""

    resolved_id_map: dict[str, str] = field(default_factory=dict)
    matches: list[ResolutionMatch] = field(default_factory=list)
    conflicts: list[str] = field(default_factory=list)
    comparisons: int = 0
    llm_calls: int = 0
    tier_used: ResolutionTier = "default"
    truncated: bool = False


def canonical_name(name: str, entity_type: str = "Entity") -> str:
    """Normalize an entity name for ``default`` resolution matching."""
    folded = unicodedata.normalize("NFKC", name).casefold().strip()
    folded = re.sub(r"\s+", " ", folded)
    if folded in _SYMBOL_SPELLING:
        return _SYMBOL_SPELLING[folded]

    tokens = [tok.strip(".,;:!?\"'()") for tok in folded.split() if tok.strip(".,;:!?\"'()")]
    if entity_type.casefold() in _ORG_TYPES:
        while len(tokens) > 1 and tokens[-1] in _ORG_SUFFIXES:
            tokens.pop()
    return " ".join(tokens)


def check_external_id_conflict(a: Mapping[str, Any], b: Mapping[str, Any]) -> str | None:
    """Return the conflicting external ID key if ``a`` and ``b`` disagree, else None."""
    for key, val_a in a.items():
        if val_a is None or val_a == "":
            continue
        val_b = b.get(key)
        if val_b is None or val_b == "":
            continue
        if str(val_a).strip() != str(val_b).strip():
            return str(key)
    return None


def levenshtein_similarity(a: str, b: str) -> float:
    """Normalized Levenshtein similarity in ``[0.0, 1.0]`` (parity with TypeScript)."""
    if a == b:
        return 1.0
    la, lb = len(a), len(b)
    if la == 0 or lb == 0:
        return 0.0
    prev = list(range(lb + 1))
    for i in range(1, la + 1):
        curr = [i] + [0] * lb
        ca = a[i - 1]
        for j in range(1, lb + 1):
            cost = 0 if ca == b[j - 1] else 1
            curr[j] = min(prev[j] + 1, curr[j - 1] + 1, prev[j - 1] + cost)
        prev = curr
    dist = prev[lb]
    return 1.0 - (dist / max(la, lb))


def _all_names(cand: EntityCandidate) -> list[str]:
    names = [cand.name]
    names.extend(cand.aliases)
    return [n for n in names if n]


def _parse_same_entity_verdict(raw: Any) -> tuple[bool, float, str]:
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
            return False, 0.0, "unparseable_llm_verdict"
        if not isinstance(data, dict):
            return False, 0.0, "invalid_llm_verdict"
    else:
        return False, 0.0, "invalid_llm_verdict"
    same = bool(data.get("same_entity", False))
    try:
        confidence = max(0.0, min(1.0, float(data.get("confidence", 0.5))))
    except (TypeError, ValueError):
        confidence = 0.5
    reason = str(data.get("reason") or ("llm_same_entity" if same else "llm_different_entity"))
    return same, confidence, reason


def _types_compatible(cand: EntityCandidate, target: EntityCandidate) -> bool:
    return target.type.casefold() == cand.type.casefold() or cand.type == "Entity" or target.type == "Entity"


def _record_conflict(
    result: ResolutionResult,
    cand: EntityCandidate,
    target: EntityCandidate,
    *,
    raise_on_conflict: bool,
) -> bool:
    conflict_key = check_external_id_conflict(cand.external_ids, target.external_ids)
    if conflict_key is None:
        return False
    msg = (
        f"External ID conflict on key '{conflict_key}' between '{cand.id}' "
        f"({cand.external_ids.get(conflict_key)!r}) and '{target.id}' "
        f"({target.external_ids.get(conflict_key)!r})."
    )
    result.conflicts.append(msg)
    if raise_on_conflict:
        raise ResolutionConflictError(
            msg,
            code="external_id_conflict",
            field=f"external_ids.{conflict_key}",
            hint="Resolve the conflicting external_ids manually before merging.",
            retryable=False,
        )
    return True


def _match_exact(
    cand: EntityCandidate,
    by_exact: Mapping[str, list[EntityCandidate]],
    result: ResolutionResult,
    *,
    raise_on_conflict: bool,
) -> ResolutionMatch | None:
    for n in _all_names(cand):
        hits = by_exact.get(n.strip(), [])
        for target in hits:
            if target.id == cand.id:
                return ResolutionMatch(cand.id, target.id, "exact", 1.0, "same_id")
            if _types_compatible(cand, target) and not _record_conflict(
                result, cand, target, raise_on_conflict=raise_on_conflict
            ):
                return ResolutionMatch(cand.id, target.id, "exact", 1.0, "exact_name")
    return None


def _match_canonical(
    cand: EntityCandidate,
    by_canon: Mapping[str, list[EntityCandidate]],
    result: ResolutionResult,
    *,
    raise_on_conflict: bool,
) -> ResolutionMatch | None:
    for n in _all_names(cand):
        cn = canonical_name(n, cand.type)
        hits = by_canon.get(cn, [])
        for target in hits:
            if _types_compatible(cand, target) and not _record_conflict(
                result, cand, target, raise_on_conflict=raise_on_conflict
            ):
                return ResolutionMatch(cand.id, target.id, "default", 0.98, "canonical_name")
    return None


def _match_fuzzy(
    cand: EntityCandidate,
    existing: Sequence[EntityCandidate],
    result: ResolutionResult,
    *,
    threshold: float,
    effective_floor: float,
    max_comparisons: int,
    raise_on_conflict: bool,
) -> tuple[ResolutionMatch | None, list[tuple[float, EntityCandidate]]]:
    undecided: list[tuple[float, EntityCandidate]] = []
    cand_canon = canonical_name(cand.name, cand.type)
    best_score = -1.0
    best_target: EntityCandidate | None = None
    for target in existing:
        if result.comparisons >= max_comparisons:
            result.truncated = True
            break
        if not _types_compatible(cand, target):
            continue
        target_canon = canonical_name(target.name, target.type)
        result.comparisons += 1
        score = levenshtein_similarity(cand_canon, target_canon)
        if score >= threshold and score > best_score:
            best_score = score
            best_target = target
        elif effective_floor <= score < threshold:
            undecided.append((score, target))

    if best_target is not None and not _record_conflict(result, cand, best_target, raise_on_conflict=raise_on_conflict):
        return ResolutionMatch(cand.id, best_target.id, "fuzzy", best_score, "fuzzy_similarity"), undecided
    return None, undecided


async def _match_llm(
    cand: EntityCandidate,
    undecided: list[tuple[float, EntityCandidate]],
    result: ResolutionResult,
    *,
    llm: LLMClient,
    max_llm_calls: int,
    raise_on_conflict: bool,
) -> ResolutionMatch | None:
    undecided.sort(key=lambda pair: pair[0], reverse=True)
    for _score, target in undecided:
        if result.llm_calls >= max_llm_calls:
            result.truncated = True
            break
        if check_external_id_conflict(cand.external_ids, target.external_ids) is not None:
            _record_conflict(result, cand, target, raise_on_conflict=raise_on_conflict)
            continue
        result.llm_calls += 1
        prompt = (
            "Determine whether these two entity records refer to the same real-world entity.\n"
            f"Entity A: name={cand.name!r}, type={cand.type!r}, aliases={list(cand.aliases)!r}\n"
            f"Entity B: name={target.name!r}, type={target.type!r}, aliases={list(target.aliases)!r}\n"
            'Reply as strict JSON: {"same_entity": bool, "confidence": float, "reason": str}.'
        )
        try:
            raw = await llm.complete(
                prompt,
                system="You are an entity resolution judge. Be conservative and precise.",
                schema={
                    "type": "object",
                    "properties": {
                        "same_entity": {"type": "boolean"},
                        "confidence": {"type": "number"},
                        "reason": {"type": "string"},
                    },
                    "required": ["same_entity"],
                },
                temperature=0.0,
            )
        except Exception as exc:
            raise map_llm_error(exc) from exc
        same, conf, reason = _parse_same_entity_verdict(raw)
        if same:
            return ResolutionMatch(cand.id, target.id, "llm", conf, reason)
    return None


async def resolve_entities(
    candidates: Sequence[EntityCandidate],
    existing: Sequence[EntityCandidate],
    *,
    tier: ResolutionTier = "default",
    threshold: float = 0.85,
    max_comparisons: int = 500,
    llm: LLMClient | None = None,
    llm_floor: float | None = None,
    max_llm_calls: int = 20,
    raise_on_conflict: bool = True,
) -> ResolutionResult:
    """Resolve ``candidates`` against ``existing`` entities using the requested tier.

    Tier ladder: ``exact`` -> ``default`` -> ``fuzzy`` -> ``llm``.
    """
    if tier not in ("exact", "default", "fuzzy", "llm"):
        raise ValueError(f"Unsupported resolution tier: {tier!r}.")
    if not (0.0 <= threshold <= 1.0):
        raise ValueError("threshold must be between 0.0 and 1.0.")
    if max_comparisons < 0:
        raise ValueError("max_comparisons must be non-negative.")

    effective_floor = llm_floor if llm_floor is not None else max(0.45, threshold - 0.30)
    result = ResolutionResult(tier_used=tier)

    if not candidates or not existing:
        for cand in candidates:
            result.resolved_id_map[cand.id] = cand.id
        return result

    # Pre-index existing entities for exact and canonical lookups
    by_exact: dict[str, list[EntityCandidate]] = {}
    by_canon: dict[str, list[EntityCandidate]] = {}
    for ex in existing:
        for n in _all_names(ex):
            by_exact.setdefault(n.strip(), []).append(ex)
            cn = canonical_name(n, ex.type)
            if cn:
                by_canon.setdefault(cn, []).append(ex)

    for cand in candidates:
        # 1. exact tier
        matched = _match_exact(cand, by_exact, result, raise_on_conflict=raise_on_conflict)

        # 2. default tier (canonicalization)
        if matched is None and tier in ("default", "fuzzy", "llm"):
            matched = _match_canonical(cand, by_canon, result, raise_on_conflict=raise_on_conflict)

        # 3. fuzzy tier (bounded by max_comparisons)
        undecided: list[tuple[float, EntityCandidate]] = []
        if matched is None and tier in ("fuzzy", "llm"):
            matched, undecided = _match_fuzzy(
                cand,
                existing,
                result,
                threshold=threshold,
                effective_floor=effective_floor,
                max_comparisons=max_comparisons,
                raise_on_conflict=raise_on_conflict,
            )

        # 4. llm tier (SameEntity judge ONLY on undecided candidates)
        if matched is None and tier == "llm" and llm is not None and undecided:
            matched = await _match_llm(
                cand,
                undecided,
                result,
                llm=llm,
                max_llm_calls=max_llm_calls,
                raise_on_conflict=raise_on_conflict,
            )

        if matched is not None:
            result.resolved_id_map[cand.id] = matched.target_id
            result.matches.append(matched)
        else:
            result.resolved_id_map[cand.id] = cand.id

    return result
