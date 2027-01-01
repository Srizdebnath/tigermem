"""Insert namespace: ``insert.text(...)`` and ``insert.facts(...)`` orchestration.

Handles:
- Content-addressed ``source_version_id`` hashing & skip-if-unchanged
- Chunking (``tokens``, ``markdown``, ``chars``)
- Tier selection & ``max_tier`` clamping (balanced default stays free & deterministic;
  passing ``llm=`` enables LLM extraction ONLY)
- Entity resolution & contradiction handling
- ``replace_source=True`` retirement and ``source_diff`` reporting
- ``placeholders=True`` for missing entity references
"""

from __future__ import annotations

import hashlib
import re
from collections.abc import Collection, Mapping, Sequence
from dataclasses import dataclass, field
from typing import Any, Protocol

from tigermem.contradiction import (
    ContradictionMode,
    InsertWarning,
    RelationRecord,
    handle_contradiction,
)
from tigermem.extraction.chunking import Chunk, ChunkMode, chunk_text, normalize_source_text
from tigermem.extraction.llm_extractor import DEFAULT_PASSES, LLMClient, LLMExtractor, PromptTemplate
from tigermem.extraction.regex_extractor import ExtractionBundle, extract_with_regex
from tigermem.extraction.spacy_extractor import SpacyExtractor, is_spacy_available
from tigermem.resolution import (
    EntityCandidate,
    ResolutionConflictError,
    ResolutionTier,
    canonical_name,
    check_external_id_conflict,
    resolve_entities,
)

ExtractionTier = str  # "off" | "regex" | "spacy" | "llm"

_EXTRACTION_LADDER = ("off", "regex", "spacy", "llm")
_RESOLUTION_LADDER = ("exact", "default", "fuzzy", "llm")
_CONTRADICTION_LADDER = ("off", "warn", "supersede", "llm")

_CEILINGS: dict[str, dict[str, str]] = {
    "light": {"extraction": "regex", "resolution": "exact", "contradiction": "warn"},
    "balanced": {"extraction": "spacy", "resolution": "fuzzy", "contradiction": "supersede"},
    "max": {"extraction": "llm", "resolution": "llm", "contradiction": "llm"},
}


def _slug(value: str) -> str:
    cleaned = re.sub(r"[^a-z0-9]+", "_", value.strip().casefold()).strip("_")
    return cleaned or "entity"


def _blake2b_24(*parts: str) -> str:
    hasher = hashlib.blake2b(digest_size=12)
    for part in parts:
        encoded = part.encode("utf-8")
        hasher.update(f"{len(encoded)}:".encode("ascii"))
        hasher.update(encoded)
    return hasher.hexdigest()


def make_entity_id(entity_type: str, name: str) -> str:
    return f"{_slug(entity_type)}:{_slug(canonical_name(name, entity_type))}"


def make_relation_id(from_id: str, rel_type: str, to_id: str) -> str:
    return f"relation:{_blake2b_24(from_id, rel_type.strip().upper().replace(' ', '_'), to_id)}"


def make_preference_id(subject_id: str, stance: str, key: str, value: str) -> str:
    return f"preference:{_blake2b_24(subject_id, stance.casefold(), key.casefold(), value.casefold())}"


def make_decision_id(actor_id: str | None, title: str) -> str:
    return f"decision:{_blake2b_24(actor_id or 'none', title.casefold())}"


def compute_source_version_id(source_id: str, normalized_text: str, *, chunk_spec: str = "") -> str:
    """Compute a deterministic content-addressed source version ID."""
    return f"sv:{_blake2b_24(source_id, chunk_spec, normalized_text)}"


def _clamp_tier(requested: str, ceiling: str, ladder: tuple[str, ...]) -> str:
    r_idx = ladder.index(requested)
    c_idx = ladder.index(ceiling)
    return ladder[min(r_idx, c_idx)]


def resolve_insert_tiers(
    *,
    extraction: str | None = None,
    resolution: ResolutionTier | None = None,
    contradiction: ContradictionMode | None = None,
    max_tier: str | None = None,
    llm_provided: bool = False,
) -> dict[str, str]:
    """Resolve effective tiers for an insert call.

    Balanced default stays free & deterministic.
    Passing ``llm=`` enables LLM extraction **only** (resolution and contradiction
    stay deterministic unless explicitly opted in).
    """
    if extraction is None:
        if llm_provided:
            eff_ext = "llm"
        elif is_spacy_available():
            eff_ext = "spacy"
        else:
            eff_ext = "regex"
    else:
        eff_ext = extraction

    eff_res = resolution if resolution is not None else "default"
    eff_con = contradiction if contradiction is not None else "warn"

    if eff_ext not in _EXTRACTION_LADDER:
        raise ValueError(f"Unsupported extraction tier: {eff_ext!r}.")
    if eff_res not in _RESOLUTION_LADDER:
        raise ValueError(f"Unsupported resolution tier: {eff_res!r}.")
    if eff_con not in _CONTRADICTION_LADDER:
        raise ValueError(f"Unsupported contradiction tier: {eff_con!r}.")

    if max_tier is not None:
        if max_tier not in _CEILINGS:
            raise ValueError(f"Unsupported max_tier: {max_tier!r}. Expected 'light', 'balanced', or 'max'.")
        cap = _CEILINGS[max_tier]
        eff_ext = _clamp_tier(eff_ext, cap["extraction"], _EXTRACTION_LADDER)
        eff_res = _clamp_tier(eff_res, cap["resolution"], _RESOLUTION_LADDER)
        eff_con = _clamp_tier(eff_con, cap["contradiction"], _CONTRADICTION_LADDER)

    return {
        "extraction": eff_ext,
        "resolution": eff_res,
        "contradiction": eff_con,
    }


@dataclass
class SourceDiff:
    kept: list[str] = field(default_factory=list)
    added: list[str] = field(default_factory=list)
    retired: list[str] = field(default_factory=list)


@dataclass
class InsertResult:
    source_id: str | None = None
    source_version_id: str | None = None
    skipped: bool = False
    entities_upserted: int = 0
    relations_upserted: int = 0
    preferences_upserted: int = 0
    decisions_upserted: int = 0
    chunks_created: int = 0
    evidence_created: int = 0
    superseded_relation_ids: list[str] = field(default_factory=list)
    llm_calls: int = 0
    tiers: dict[str, str] = field(default_factory=dict)
    warnings: list[InsertWarning] = field(default_factory=list)
    source_diff: SourceDiff | None = None


class InsertBackend(Protocol):
    """Minimal storage/ops contract consumed by :class:`InsertNamespace`."""

    async def has_source_version(self, source_id: str, source_version_id: str) -> bool: ...
    async def list_entities(self) -> list[EntityCandidate]: ...
    async def upsert_entity(self, record: dict[str, Any]) -> str: ...
    async def list_current_relations(self) -> list[RelationRecord]: ...
    async def upsert_relation(self, record: dict[str, Any]) -> str: ...
    async def retire_relation(self, relation_id: str, *, valid_to: str | None, invalidated_by: str | None) -> None: ...
    async def upsert_preference(self, record: dict[str, Any]) -> str: ...
    async def upsert_decision(self, record: dict[str, Any]) -> str: ...
    async def record_source_version(
        self,
        source_id: str,
        source_version_id: str,
        *,
        chunks: Sequence[Chunk],
        fact_ids: Sequence[str],
    ) -> None: ...
    async def list_facts_for_other_versions(self, source_id: str, keep_version_id: str) -> set[str]: ...
    async def retire_fact(self, fact_id: str, *, source_id: str) -> None: ...
    async def record_evidence(self, record: dict[str, Any]) -> None: ...


class InsertNamespace:
    """High-level ``graph.insert`` namespace providing ``text`` and ``facts``."""

    def __init__(self, backend: InsertBackend) -> None:
        self.backend = backend

    async def text(
        self,
        text: str,
        *,
        source_id: str,
        event_time: str | None = None,
        chunking: ChunkMode = "tokens",
        max_tokens: int = 512,
        overlap_tokens: int = 64,
        extraction: str | None = None,
        resolution: ResolutionTier | None = None,
        contradiction: ContradictionMode | None = None,
        max_tier: str | None = None,
        force: bool = False,
        replace_source: bool = False,
        placeholders: bool = False,
        llm: LLMClient | None = None,
        instructions: str = "",
        prompts: Mapping[str, PromptTemplate] | None = None,
        passes: Sequence[str] = DEFAULT_PASSES,
        fuzzy_threshold: float = 0.85,
        max_comparisons: int = 500,
        single_value_types: Collection[str] | None = None,
        spacy_model: str = "en_core_web_sm",
    ) -> InsertResult:
        """Ingest unstructured text into the graph with provenance and versioning."""
        if not source_id or not source_id.strip():
            raise ValueError("source_id must be a non-empty string.")

        normalized = normalize_source_text(text)
        chunk_spec = f"{chunking}:{max_tokens}:{overlap_tokens}"
        sv_id = compute_source_version_id(source_id, normalized, chunk_spec=chunk_spec)

        tiers = resolve_insert_tiers(
            extraction=extraction,
            resolution=resolution,
            contradiction=contradiction,
            max_tier=max_tier,
            llm_provided=llm is not None,
        )
        result = InsertResult(source_id=source_id, source_version_id=sv_id, tiers=tiers)

        if not force and await self.backend.has_source_version(source_id, sv_id):
            result.skipped = True
            return result

        chunks = chunk_text(
            normalized,
            mode=chunking,
            max_tokens=max_tokens,
            overlap_tokens=overlap_tokens,
        )
        result.chunks_created = len(chunks)

        if tiers["extraction"] == "off":
            await self.backend.record_source_version(source_id, sv_id, chunks=chunks, fact_ids=())
            return result

        # Extract per chunk
        entities: list[dict[str, Any]] = []
        relations: list[dict[str, Any]] = []
        preferences: list[dict[str, Any]] = []
        decisions: list[dict[str, Any]] = []
        evidence: list[dict[str, Any]] = []

        for ch in chunks:
            bundle: ExtractionBundle
            if tiers["extraction"] == "llm":
                if llm is None:
                    bundle = extract_with_regex(ch.text, base_offset=ch.start_offset, passes=tuple(passes))
                    result.tiers["extraction"] = "regex"
                    result.warnings.append(
                        InsertWarning(
                            code="llm_unavailable",
                            field="extraction",
                            message="extraction='llm' requested without llm=; fell back to regex.",
                        )
                    )
                else:
                    extractor = LLMExtractor(llm, instructions=instructions, prompts=prompts)
                    bundle, calls = await extractor.extract(
                        ch.text,
                        base_offset=ch.start_offset,
                        section=ch.section,
                        passes=passes,
                    )
                    result.llm_calls += calls
            elif tiers["extraction"] == "spacy":
                sp_ext = SpacyExtractor(model=spacy_model)
                bundle = sp_ext.extract(ch.text, base_offset=ch.start_offset, passes=tuple(passes))
            else:
                bundle = extract_with_regex(ch.text, base_offset=ch.start_offset, passes=tuple(passes))

            chunk_id = f"{sv_id}:chunk:{ch.index}"
            for ent in bundle.entities:
                ent_id = make_entity_id(ent.type, ent.name)
                entities.append(
                    {
                        "id": ent_id,
                        "type": ent.type,
                        "name": ent.name,
                        "aliases": list(ent.aliases),
                        "properties": dict(ent.properties),
                        "external_ids": {},
                        "placeholder": False,
                    }
                )
                if ent.quote:
                    evidence.append(
                        {
                            "target_id": ent_id,
                            "source_id": source_id,
                            "source_version": sv_id,
                            "chunk_id": chunk_id,
                            "quote": ent.quote,
                            "start_offset": ent.start_offset,
                            "end_offset": ent.end_offset,
                            "confidence": ent.confidence,
                        }
                    )

            for rel in bundle.relations:
                from_id = make_entity_id(rel.from_type, rel.from_name)
                to_id = make_entity_id(rel.to_type, rel.to_name)
                rel_id = make_relation_id(from_id, rel.type, to_id)
                relations.append(
                    {
                        "id": rel_id,
                        "from_id": from_id,
                        "from_name": rel.from_name,
                        "from_type": rel.from_type,
                        "type": rel.type,
                        "to_id": to_id,
                        "to_name": rel.to_name,
                        "to_type": rel.to_type,
                        "event_time": rel.event_time or event_time,
                        "properties": dict(rel.properties),
                    }
                )
                if rel.quote:
                    evidence.append(
                        {
                            "target_id": rel_id,
                            "source_id": source_id,
                            "source_version": sv_id,
                            "chunk_id": chunk_id,
                            "quote": rel.quote,
                            "start_offset": rel.start_offset,
                            "end_offset": rel.end_offset,
                            "confidence": rel.confidence,
                        }
                    )

            for pref in bundle.preferences:
                subj_id = make_entity_id("Entity", pref.subject_name)
                pref_id = make_preference_id(subj_id, pref.stance, pref.key, pref.value)
                preferences.append(
                    {
                        "id": pref_id,
                        "subject_id": subj_id,
                        "stance": pref.stance,
                        "key": pref.key,
                        "value": pref.value,
                        "strength": pref.strength,
                        "event_time": event_time,
                    }
                )
                if pref.quote:
                    evidence.append(
                        {
                            "target_id": pref_id,
                            "source_id": source_id,
                            "source_version": sv_id,
                            "chunk_id": chunk_id,
                            "quote": pref.quote,
                            "start_offset": pref.start_offset,
                            "end_offset": pref.end_offset,
                            "confidence": pref.confidence,
                        }
                    )

            for dec in bundle.decisions:
                actor_id = make_entity_id("Entity", dec.actor_name) if dec.actor_name else None
                dec_id = make_decision_id(actor_id, dec.title)
                decisions.append(
                    {
                        "id": dec_id,
                        "actor_id": actor_id,
                        "title": dec.title,
                        "summary": dec.summary,
                        "status": dec.status,
                        "outcome": dec.outcome,
                        "event_time": event_time,
                    }
                )
                if dec.quote:
                    evidence.append(
                        {
                            "target_id": dec_id,
                            "source_id": source_id,
                            "source_version": sv_id,
                            "chunk_id": chunk_id,
                            "quote": dec.quote,
                            "start_offset": dec.start_offset,
                            "end_offset": dec.end_offset,
                            "confidence": dec.confidence,
                        }
                    )

        facts_res = await self.facts(
            entities=entities,
            relations=relations,
            preferences=preferences,
            decisions=decisions,
            evidence=evidence,
            source_id=source_id,
            source_version_id=sv_id,
            event_time=event_time,
            resolution=tiers["resolution"],  # type: ignore[arg-type]
            contradiction=tiers["contradiction"],  # type: ignore[arg-type]
            replace_source=replace_source,
            placeholders=placeholders,
            llm=llm,
            fuzzy_threshold=fuzzy_threshold,
            max_comparisons=max_comparisons,
            single_value_types=single_value_types,
            chunks=chunks,
        )
        result.entities_upserted = facts_res.entities_upserted
        result.relations_upserted = facts_res.relations_upserted
        result.preferences_upserted = facts_res.preferences_upserted
        result.decisions_upserted = facts_res.decisions_upserted
        result.evidence_created = facts_res.evidence_created
        result.superseded_relation_ids = facts_res.superseded_relation_ids
        result.llm_calls += facts_res.llm_calls
        result.warnings.extend(facts_res.warnings)
        result.source_diff = facts_res.source_diff
        return result

    async def facts(
        self,
        *,
        entities: Sequence[Mapping[str, Any]] = (),
        relations: Sequence[Mapping[str, Any]] = (),
        preferences: Sequence[Mapping[str, Any]] = (),
        decisions: Sequence[Mapping[str, Any]] = (),
        evidence: Sequence[Mapping[str, Any]] = (),
        source_id: str | None = None,
        source_version_id: str | None = None,
        event_time: str | None = None,
        resolution: ResolutionTier = "default",
        contradiction: ContradictionMode = "warn",
        replace_source: bool = False,
        placeholders: bool = False,
        llm: LLMClient | None = None,
        fuzzy_threshold: float = 0.85,
        max_comparisons: int = 500,
        single_value_types: Collection[str] | None = None,
        chunks: Sequence[Chunk] = (),
    ) -> InsertResult:
        """Directly insert structured facts without running text extraction."""
        result = InsertResult(
            source_id=source_id,
            source_version_id=source_version_id,
            tiers={"extraction": "off", "resolution": resolution, "contradiction": contradiction},
        )

        existing_entities = await self.backend.list_entities()
        existing_by_id = {e.id: e for e in existing_entities}

        # Deduplicate incoming entities by ID & check external_id conflicts
        incoming_candidates: list[EntityCandidate] = []
        entity_payloads: dict[str, dict[str, Any]] = {}
        for raw in entities:
            etype = str(raw.get("type") or "Entity")
            name = str(raw.get("name") or raw.get("id") or "")
            eid = str(raw.get("id") or make_entity_id(etype, name))
            ext_ids = {str(k): str(v) for k, v in (raw.get("external_ids") or {}).items()}
            if eid in entity_payloads:
                conflict = check_external_id_conflict(entity_payloads[eid].get("external_ids", {}), ext_ids)
                if conflict:
                    raise ResolutionConflictError(
                        f"External ID conflict on key '{conflict}' for entity '{eid}'.",
                        code="external_id_conflict",
                        field=f"external_ids.{conflict}",
                    )
                entity_payloads[eid]["external_ids"].update(ext_ids)
                continue
            payload = {
                "id": eid,
                "type": etype,
                "name": name,
                "aliases": list(raw.get("aliases") or ()),
                "properties": dict(raw.get("properties") or {}),
                "external_ids": ext_ids,
                "placeholder": bool(raw.get("placeholder", False)),
            }
            entity_payloads[eid] = payload
            incoming_candidates.append(
                EntityCandidate(
                    id=eid,
                    name=name,
                    type=etype,
                    aliases=tuple(payload["aliases"]),
                    external_ids=ext_ids,
                )
            )

        res_out = await resolve_entities(
            incoming_candidates,
            existing_entities,
            tier=resolution,
            threshold=fuzzy_threshold,
            max_comparisons=max_comparisons,
            llm=llm,
        )
        result.llm_calls += res_out.llm_calls
        id_map = dict(res_out.resolved_id_map)

        known_entity_ids: set[str] = set(existing_by_id.keys())
        for eid, payload in entity_payloads.items():
            target_id = id_map.get(eid, eid)
            payload["id"] = target_id
            saved_id = await self.backend.upsert_entity(payload)
            known_entity_ids.add(saved_id)
            result.entities_upserted += 1

        # Helper for placeholder entity creation
        async def _ensure_entity(raw_id: str, name: str | None = None, etype: str = "Entity") -> str:
            mapped = id_map.get(raw_id, raw_id)
            if mapped in known_entity_ids:
                return mapped
            if placeholders:
                saved = await self.backend.upsert_entity(
                    {
                        "id": mapped,
                        "type": etype,
                        "name": name or mapped.split(":", 1)[-1].replace("_", " "),
                        "aliases": [],
                        "properties": {},
                        "external_ids": {},
                        "placeholder": True,
                    }
                )
                known_entity_ids.add(saved)
                result.entities_upserted += 1
                return saved
            return mapped

        current_relations = await self.backend.list_current_relations()
        emitted_fact_ids: list[str] = []

        for raw in relations:
            from_id = await _ensure_entity(
                str(raw["from_id"]),
                raw.get("from_name"),
                str(raw.get("from_type") or "Entity"),
            )
            to_id = await _ensure_entity(
                str(raw["to_id"]),
                raw.get("to_name"),
                str(raw.get("to_type") or "Entity"),
            )
            rel_type = str(raw["type"]).strip().upper().replace(" ", "_")
            rel_id = str(raw.get("id") or make_relation_id(from_id, rel_type, to_id))
            rel_record = RelationRecord(
                id=rel_id,
                from_id=from_id,
                type=rel_type,
                to_id=to_id,
                event_time=raw.get("event_time") or event_time,
                is_current=True,
                certified=raw.get("certified"),
                properties=dict(raw.get("properties") or {}),
            )

            con_res = await handle_contradiction(
                rel_record,
                current_relations,
                mode=contradiction,
                single_value_types=single_value_types,
                llm=llm,
            )
            result.llm_calls += con_res.llm_calls
            result.warnings.extend(con_res.warnings)

            for sup_id in con_res.superseded_ids:
                await self.backend.retire_relation(sup_id, valid_to=rel_record.event_time, invalidated_by=rel_id)
                result.superseded_relation_ids.append(sup_id)

            if con_res.action != "duplicate":
                saved_id = await self.backend.upsert_relation(
                    {
                        "id": rel_id,
                        "from_id": from_id,
                        "type": rel_type,
                        "to_id": to_id,
                        "event_time": rel_record.event_time,
                        "properties": rel_record.properties,
                        "is_current": True,
                        "certified": rel_record.certified,
                    }
                )
                current_relations.append(rel_record)
                result.relations_upserted += 1
                emitted_fact_ids.append(saved_id)
            else:
                emitted_fact_ids.append(rel_id)

        for raw in preferences:
            subj_id = await _ensure_entity(str(raw["subject_id"]))
            stance = str(raw.get("stance") or "prefer")
            key = str(raw.get("key") or "preference")
            value = str(raw.get("value") or "")
            pref_id = str(raw.get("id") or make_preference_id(subj_id, stance, key, value))
            saved_id = await self.backend.upsert_preference(
                {
                    "id": pref_id,
                    "subject_id": subj_id,
                    "stance": stance,
                    "key": key,
                    "value": value,
                    "strength": float(raw.get("strength", 0.8)),
                    "event_time": raw.get("event_time") or event_time,
                }
            )
            result.preferences_upserted += 1
            emitted_fact_ids.append(saved_id)

        for raw in decisions:
            actor_id = await _ensure_entity(str(raw["actor_id"])) if raw.get("actor_id") else None
            title = str(raw["title"])
            dec_id = str(raw.get("id") or make_decision_id(actor_id, title))
            saved_id = await self.backend.upsert_decision(
                {
                    "id": dec_id,
                    "actor_id": actor_id,
                    "title": title,
                    "summary": str(raw.get("summary") or title),
                    "status": str(raw.get("status") or "accepted"),
                    "outcome": raw.get("outcome"),
                    "event_time": raw.get("event_time") or event_time,
                }
            )
            result.decisions_upserted += 1
            emitted_fact_ids.append(saved_id)

        for ev in evidence:
            await self.backend.record_evidence(dict(ev))
            result.evidence_created += 1

        if source_id and source_version_id:
            if replace_source:
                old_facts = await self.backend.list_facts_for_other_versions(source_id, source_version_id)
                new_set = set(emitted_fact_ids)
                kept = sorted(old_facts & new_set)
                added = sorted(new_set - old_facts)
                retired = sorted(old_facts - new_set)
                for fid in retired:
                    await self.backend.retire_fact(fid, source_id=source_id)
                result.source_diff = SourceDiff(kept=kept, added=added, retired=retired)

            await self.backend.record_source_version(
                source_id,
                source_version_id,
                chunks=chunks,
                fact_ids=emitted_fact_ids,
            )

        return result
