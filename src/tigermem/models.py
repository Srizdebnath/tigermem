from __future__ import annotations

from datetime import datetime
from typing import Annotated, Any, Generic, Literal, TypeVar

from pydantic import BaseModel, BeforeValidator, ConfigDict, Field, field_validator, model_validator

from .ids import (
    clean_name,
    normalize_rel_type,
    normalize_text,
    reject_proto_keys,
    require_clean_json,
    require_json_depth,
)

T = TypeVar("T")

JsonValue = None | bool | int | float | str | list["JsonValue"] | dict[str, "JsonValue"]

Stance = Literal["preference", "disinterest"]
Status = Literal["active", "completed", "reversed"]
Outcome = Literal["created", "updated", "unchanged"]
QuoteAlignment = Literal["exact", "normalized"]
EndReason = Literal["ended", "superseded", "judge", "source"]
TimelineChange = Literal[
    "entity_created",
    "entity_updated",
    "relation_added",
    "relation_updated",
    "relation_retired",
    "preference_added",
    "preference_updated",
    "preference_retired",
    "decision_added",
    "decision_updated",
    "entity_merged",
    "entity_retyped",
    "entity_deleted",
    "relation_deleted",
]
SyncStatus = Literal["unchanged", "added", "updated", "moved", "removed", "skipped", "failed"]
PruneCriterion = Literal["min_relevance", "older_than", "orphaned", "retired_source"]
ContextKind = Literal["passage", "relation", "preference", "decision", "entity"]
ContextLabel = Literal["certified", "conflict", "unsourced", "via_hub", "retired"]


LLM_TIMEOUT = 120.0
LLM_CONCURRENCY = 4
LLM_MAX_TOKENS = 8192
LLM_MAX_RETRIES = 3


def _validate_clean_props(value: Any) -> Any:
    if value is None:
        return {}
    reject_proto_keys(value)
    require_json_depth("properties", value)
    require_clean_json("properties", value)
    return value


def _validate_external_ids(value: Any) -> Any:
    if value is None:
        return {}
    reject_proto_keys(value)
    require_json_depth("external_ids", value)
    require_clean_json("external_ids", value)
    return value


def _parse_iso_dt(value: Any) -> datetime | None:
    if value is None:
        return None
    if isinstance(value, datetime):
        return value
    if isinstance(value, str):
        text = value.strip()
        if not text:
            return None
        if text.endswith("Z"):
            text = f"{text[:-1]}+00:00"
        return datetime.fromisoformat(text)
    raise ValueError(f"expected ISO 8601 datetime string or datetime, got {type(value).__name__}")


def _coerce_entity_ref(value: Any) -> str:
    if isinstance(value, str):
        return value
    if isinstance(value, dict) and "id" in value and isinstance(value["id"], str):
        return value["id"]
    if isinstance(value, EntityRefInput):
        return value.id
    raise ValueError("entity reference must be an entity id string or {'id': '...'}")


FactsTime = Annotated[datetime | None, BeforeValidator(_parse_iso_dt)]


class InputModel(BaseModel):
    """Base model for user/agent input DTOs: forbids unknown keys and rejects __proto__."""

    model_config = ConfigDict(extra="forbid", populate_by_name=True)

    @model_validator(mode="before")
    @classmethod
    def _guard_proto(cls, data: Any) -> Any:
        if isinstance(data, dict):
            reject_proto_keys(data)
        return data


class TopInputModel(InputModel):
    """Top-level input model marker."""


# --- Evidence, Warnings, Schema Violations ---


class Evidence(BaseModel):
    source_id: str
    source_version: str
    chunk_id: str | None = None
    quote: str | None = None
    start_offset: int | None = None
    end_offset: int | None = None
    confidence: float | None = Field(default=None, ge=0.0, le=1.0)
    alignment: QuoteAlignment | None = None


class EvidenceRecord(Evidence):
    id: str
    target_id: str
    created_at: datetime | None = None


class InsertWarning(BaseModel):
    code: str
    message: str
    field: str | None = None
    detail: dict[str, Any] = Field(default_factory=dict)


class SchemaViolation(BaseModel):
    code: str
    message: str
    target_type: str | None = None
    target_id: str | None = None
    field: str | None = None
    value: Any = None


# --- Core Domain Models ---


class Entity(BaseModel):
    id: str
    type: str
    name: str
    aliases: list[str] = Field(default_factory=list)
    external_ids: dict[str, Any] = Field(default_factory=dict)
    properties: dict[str, Any] = Field(default_factory=dict)
    placeholder: bool = False
    relevance: float = 1.0
    created_at: datetime | None = None
    updated_at: datetime | None = None
    source_ids: list[str] = Field(default_factory=list)


class Certification(BaseModel):
    by: str
    at: datetime | None = None
    note: str | None = None


class Correction(BaseModel):
    by: str | None = None
    at: datetime | None = None
    note: str | None = None
    reason: str | None = None


class StatusChange(BaseModel):
    from_status: Status | None = None
    to_status: Status
    at: datetime | None = None
    reason: str | None = None


class PropertyChange(BaseModel):
    key: str
    before: Any = None
    after: Any = None


class Relation(BaseModel):
    id: str
    from_entity: str
    type: str
    to_entity: str
    properties: dict[str, Any] = Field(default_factory=dict)
    evidence: list[Evidence] = Field(default_factory=list)
    event_time: datetime | None = None
    valid_to: datetime | None = None
    known_at: datetime | None = None
    revision: int = Field(default=1, ge=1)
    is_current: bool = True
    invalidated_by: str | None = None
    end_reason: EndReason | None = None
    certified: Certification | None = None
    correction: Correction | None = None
    relevance: float = 1.0
    created_at: datetime | None = None
    updated_at: datetime | None = None


class RevisedRelation(Relation):
    previous_revision: int | None = None
    changes: list[PropertyChange] = Field(default_factory=list)


class CorrectedRelation(BaseModel):
    relation: Relation
    revision: int
    changes: list[PropertyChange] = Field(default_factory=list)


class Preference(BaseModel):
    id: str
    subject_entity: str
    stance: Stance
    key: str
    value_entity: str
    strength: float = Field(default=1.0, ge=0.0, le=1.0)
    properties: dict[str, Any] = Field(default_factory=dict)
    evidence: list[Evidence] = Field(default_factory=list)
    event_time: datetime | None = None
    valid_to: datetime | None = None
    known_at: datetime | None = None
    revision: int = Field(default=1, ge=1)
    is_current: bool = True
    invalidated_by: str | None = None
    created_at: datetime | None = None
    updated_at: datetime | None = None


class RevisedPreference(Preference):
    previous_revision: int | None = None
    changes: list[PropertyChange] = Field(default_factory=list)


class CorrectedPreference(BaseModel):
    preference: Preference
    revision: int
    changes: list[PropertyChange] = Field(default_factory=list)


class DecisionStep(BaseModel):
    order: int
    relation_id: str
    note: str | None = None


class DecisionTrace(BaseModel):
    id: str
    actor_entity: str | None = None
    title: str
    summary: str = ""
    rationale: str | None = None
    status: Status = "active"
    outcome_entity: str | None = None
    alternative_entities: list[str] = Field(default_factory=list)
    steps: list[DecisionStep] = Field(default_factory=list)
    evidence: list[Evidence] = Field(default_factory=list)
    properties: dict[str, Any] = Field(default_factory=dict)
    event_time: datetime | None = None
    known_at: datetime | None = None
    status_history: list[StatusChange] = Field(default_factory=list)
    created_at: datetime | None = None
    updated_at: datetime | None = None


# --- Merges, Sources, Tombstones ---


class MergeRewrite(BaseModel):
    kind: Literal["relation", "preference", "decision", "evidence", "entity_ref"]
    target_id: str
    field: str
    old_value: str
    new_value: str


class MergeRecord(BaseModel):
    id: str
    survivor_id: str
    absorbed_id: str
    actor: str | None = None
    note: str | None = None
    reverted: bool = False
    merged_at: datetime | None = None
    reverted_at: datetime | None = None
    rewrites: list[MergeRewrite] = Field(default_factory=list)


class SourceDiff(BaseModel):
    kept: int = 0
    added: int = 0
    retired: int = 0
    kept_ids: list[str] = Field(default_factory=list)
    added_ids: list[str] = Field(default_factory=list)
    retired_ids: list[str] = Field(default_factory=list)


class SourceVersion(BaseModel):
    id: str
    source_id: str
    content_hash: str
    chunk_count: int = 0
    event_time: datetime | None = None
    created_at: datetime | None = None
    complete: bool = True
    metadata: dict[str, Any] = Field(default_factory=dict)


class SourceInfo(BaseModel):
    source_id: str
    node_id: str
    current_version: str | None = None
    version_count: int = 0
    metadata: dict[str, Any] = Field(default_factory=dict)
    created_at: datetime | None = None
    updated_at: datetime | None = None


class QuoteDrift(BaseModel):
    evidence_id: str
    target_id: str
    source_id: str
    old_quote: str
    status: Literal["missing", "moved", "changed"]


class QuoteCheck(BaseModel):
    checked: int = 0
    exact: int = 0
    drifted: list[QuoteDrift] = Field(default_factory=list)


class Tombstone(BaseModel):
    id: str
    kind: Literal["entity", "relation", "preference", "decision", "source"]
    target_id: str
    deleted_at: datetime
    actor: str | None = None
    reason: str | None = None


# --- Diff & Insert Results ---


class EntityUpdate(BaseModel):
    id: str
    changes: list[PropertyChange] = Field(default_factory=list)


class TimelineEvent(BaseModel):
    change: TimelineChange
    at: datetime | None = None
    target_id: str
    target_type: str | None = None
    summary: str = ""
    detail: dict[str, Any] = Field(default_factory=dict)


class GraphDiff(BaseModel):
    since: datetime | None = None
    until: datetime | None = None
    entities_created: list[Entity] = Field(default_factory=list)
    entities_updated: list[EntityUpdate] = Field(default_factory=list)
    relations_added: list[Relation] = Field(default_factory=list)
    relations_updated: list[RevisedRelation] = Field(default_factory=list)
    relations_retired: list[Relation] = Field(default_factory=list)
    preferences_added: list[Preference] = Field(default_factory=list)
    decisions_added: list[DecisionTrace] = Field(default_factory=list)
    timeline: list[TimelineEvent] = Field(default_factory=list)
    truncated: bool = False


class HeldFact(BaseModel):
    kind: Literal["relation", "preference", "decision", "entity"]
    id: str
    reason: str


class InsertResult(BaseModel):
    source_id: str | None = None
    source_version: str | None = None
    outcome: Outcome = "created"
    entities_created: int = 0
    entities_updated: int = 0
    relations_created: int = 0
    relations_updated: int = 0
    preferences_created: int = 0
    decisions_created: int = 0
    evidence_created: int = 0
    warnings: list[InsertWarning] = Field(default_factory=list)
    source_diff: SourceDiff | None = None
    tiers: dict[str, str] = Field(default_factory=dict)
    held: list[HeldFact] = Field(default_factory=list)


# --- Sync & Code Results ---


class SyncedSource(BaseModel):
    source_id: str
    path: str
    status: SyncStatus
    source_version: str | None = None
    reason: str | None = None


class SourceRetireResult(BaseModel):
    source_id: str
    retired_relations: int = 0
    retired_preferences: int = 0
    reversed_decisions: int = 0


class SyncResult(BaseModel):
    root: str
    dry_run: bool = False
    sources: list[SyncedSource] = Field(default_factory=list)
    retired: list[SourceRetireResult] = Field(default_factory=list)
    warnings: list[InsertWarning] = Field(default_factory=list)


class WaitingSource(BaseModel):
    source_id: str
    path: str
    reason: str


class CodeLimits(BaseModel):
    max_files: int = 5000
    max_file_bytes: int = 1_000_000


class CodeSkip(BaseModel):
    path: str
    reason: str


class CodeNotice(BaseModel):
    code: str
    message: str


class CodeFile(BaseModel):
    path: str
    language: str
    symbols: int = 0
    edges: int = 0


class CodeTotals(BaseModel):
    files: int = 0
    symbols: int = 0
    edges: int = 0
    skipped: int = 0


class CodeIndexResult(BaseModel):
    root: str
    commit: str | None = None
    files: list[CodeFile] = Field(default_factory=list)
    skipped: list[CodeSkip] = Field(default_factory=list)
    notices: list[CodeNotice] = Field(default_factory=list)
    totals: CodeTotals = Field(default_factory=CodeTotals)


# --- Pagination, Delete, Maintenance ---


class UnmergeResult(BaseModel):
    merge_id: str
    survivor_id: str
    restored_id: str
    reverted_rewrites: int = 0


class Page(BaseModel, Generic[T]):
    items: list[T] = Field(default_factory=list)
    next_cursor: str | None = None
    total: int | None = None


class DeleteResult(BaseModel):
    deleted: bool = True
    id: str
    kind: str
    related_deleted: int = 0


class SourceEraseResult(DeleteResult):
    entities_deleted: int = 0
    relations_deleted: int = 0
    evidence_deleted: int = 0


class EntityLabel(BaseModel):
    id: str
    type: str
    name: str


class RelationLabel(BaseModel):
    id: str
    type: str
    from_entity: str
    to_entity: str


class PrunedEntity(EntityLabel):
    criterion: PruneCriterion
    reason: str | None = None


class PrunedRelation(RelationLabel):
    criterion: PruneCriterion
    reason: str | None = None


class DecayResult(BaseModel):
    dry_run: bool = True
    updated_entities: int = 0
    updated_relations: int = 0


class PruneResult(BaseModel):
    dry_run: bool = True
    entities: list[PrunedEntity] = Field(default_factory=list)
    relations: list[PrunedRelation] = Field(default_factory=list)
    total_entities: int = 0
    total_relations: int = 0


class DedupeGroup(BaseModel):
    survivor_id: str
    absorbed_ids: list[str] = Field(default_factory=list)
    reason: str = ""


class DedupeResult(BaseModel):
    dry_run: bool = True
    groups: list[DedupeGroup] = Field(default_factory=list)
    merged: int = 0


class MigrateAttributesResult(BaseModel):
    dry_run: bool = True
    entity_type: str
    affected: int = 0


class RenameTypeResult(BaseModel):
    old_type: str
    new_type: str
    renamed: int = 0


class RetypeResult(BaseModel):
    old_id: str
    new_id: str
    old_type: str
    new_type: str
    rewrites: int = 0


class DuplicateEntityGroup(BaseModel):
    type: str
    entity_ids: list[str] = Field(default_factory=list)
    similarity: float = Field(default=1.0, ge=0.0, le=1.0)
    reason: str = ""


# --- Cypher & Query Plan ---


class CypherResult(BaseModel):
    columns: list[str] = Field(default_factory=list)
    rows: list[dict[str, Any]] = Field(default_factory=list)
    truncated: bool = False


class PlanNode(InputModel):
    var: str
    label: str | None = None


class PlanRelation(InputModel):
    var: str
    type: str | None = None
    from_var: str
    to_var: str


class PlanFilter(InputModel):
    var: str
    field: str
    op: Literal["eq", "ne", "in", "contains", "gt", "gte", "lt", "lte"]
    value: Any


class PlanOrder(InputModel):
    var: str
    field: str
    desc: bool = False


class QueryPlan(TopInputModel):
    nodes: list[PlanNode] = Field(default_factory=list)
    relations: list[PlanRelation] = Field(default_factory=list)
    filters: list[PlanFilter] = Field(default_factory=list)
    select: list[tuple[str, str]] = Field(default_factory=list)
    order_by: list[PlanOrder] = Field(default_factory=list)
    limit: int = Field(default=100, ge=1, le=10000)


class QueryResult(BaseModel):
    rows: list[dict[str, Any]] = Field(default_factory=list)
    truncated: bool = False


# --- Input DTOs & Extraction ---


class EntityRefInput(InputModel):
    id: str


EntityRef = Annotated[str, BeforeValidator(_coerce_entity_ref)]


class EntityInput(InputModel):
    id: str | None = None
    type: str
    name: str
    aliases: list[str] = Field(default_factory=list)
    external_ids: dict[str, Any] = Field(default_factory=dict)
    properties: dict[str, Any] = Field(default_factory=dict)
    placeholder: bool = False

    @field_validator("type", "name", mode="before")
    @classmethod
    def _clean_text(cls, value: Any) -> Any:
        return clean_name(value) if isinstance(value, str) else value

    @field_validator("properties", mode="before")
    @classmethod
    def _check_props(cls, value: Any) -> Any:
        return _validate_clean_props(value)

    @field_validator("external_ids", mode="before")
    @classmethod
    def _check_ext_ids(cls, value: Any) -> Any:
        return _validate_external_ids(value)


class EvidenceInput(InputModel):
    source_id: str | None = None
    source_version: str | None = None
    chunk_id: str | None = None
    quote: str | None = None
    start_offset: int | None = None
    end_offset: int | None = None
    confidence: float | None = Field(default=None, ge=0.0, le=1.0)


class CertificationInput(InputModel):
    by: str
    note: str | None = None


class RelationInput(InputModel):
    id: str | None = None
    from_entity: EntityRef
    type: str
    to_entity: EntityRef
    properties: dict[str, Any] = Field(default_factory=dict)
    evidence: list[EvidenceInput] = Field(default_factory=list)
    event_time: FactsTime = None
    valid_to: FactsTime = None
    certified: CertificationInput | None = None

    @field_validator("type", mode="before")
    @classmethod
    def _norm_type(cls, value: Any) -> Any:
        return normalize_rel_type(value) if isinstance(value, str) else value

    @field_validator("properties", mode="before")
    @classmethod
    def _check_props(cls, value: Any) -> Any:
        return _validate_clean_props(value)


class PreferenceInput(InputModel):
    id: str | None = None
    subject_entity: EntityRef
    stance: Stance = "preference"
    key: str
    value_entity: EntityRef
    strength: float = Field(default=1.0, ge=0.0, le=1.0)
    properties: dict[str, Any] = Field(default_factory=dict)
    evidence: list[EvidenceInput] = Field(default_factory=list)
    event_time: FactsTime = None

    @field_validator("key", mode="before")
    @classmethod
    def _clean_key(cls, value: Any) -> Any:
        return normalize_text(value).strip() if isinstance(value, str) else value

    @field_validator("properties", mode="before")
    @classmethod
    def _check_props(cls, value: Any) -> Any:
        return _validate_clean_props(value)


class DecisionTraceInput(InputModel):
    id: str | None = None
    actor_entity: EntityRef | None = None
    title: str
    summary: str = ""
    rationale: str | None = None
    status: Status = "active"
    outcome_entity: EntityRef | None = None
    alternative_entities: list[EntityRef] = Field(default_factory=list)
    steps: list[DecisionStep] = Field(default_factory=list)
    evidence: list[EvidenceInput] = Field(default_factory=list)
    properties: dict[str, Any] = Field(default_factory=dict)
    event_time: FactsTime = None

    @field_validator("title", mode="before")
    @classmethod
    def _clean_title(cls, value: Any) -> Any:
        return normalize_text(value).strip() if isinstance(value, str) else value

    @field_validator("properties", mode="before")
    @classmethod
    def _check_props(cls, value: Any) -> Any:
        return _validate_clean_props(value)


class Extraction(TopInputModel):
    entities: list[EntityInput] = Field(default_factory=list)
    relations: list[RelationInput] = Field(default_factory=list)
    preferences: list[PreferenceInput] = Field(default_factory=list)
    decisions: list[DecisionTraceInput] = Field(default_factory=list)


class ExportFacts(Extraction):
    namespace: str | None = None
    exported_at: datetime | None = None
    schema_version: str | None = None


# --- Snapshots & LLM Config ---


class SnapshotHeader(BaseModel):
    kind: Literal["header"] = "header"
    format_version: int = 1
    namespace: str
    exported_at: datetime | None = None


class SnapshotNode(BaseModel):
    kind: Literal["node"] = "node"
    label: str
    id: str
    props: dict[str, Any] = Field(default_factory=dict)
    extra_label: str | None = None


class SnapshotEdge(BaseModel):
    kind: Literal["edge"] = "edge"
    type: str
    from_label: str
    from_id: str
    to_label: str
    to_id: str
    props: dict[str, Any] = Field(default_factory=dict)


class SnapshotEnd(BaseModel):
    kind: Literal["end"] = "end"
    nodes: int = 0
    edges: int = 0


SnapshotRow = SnapshotHeader | SnapshotNode | SnapshotEdge | SnapshotEnd


class SnapshotImport(BaseModel):
    namespace: str
    nodes: int = 0
    edges: int = 0


class LLMConfig(TopInputModel):
    provider: str
    model: str
    api_key: str | None = None
    base_url: str | None = None
    timeout: float = Field(default=LLM_TIMEOUT, gt=0)
    concurrency: int = Field(default=LLM_CONCURRENCY, ge=1)
    max_tokens: int = Field(default=LLM_MAX_TOKENS, ge=1)
    max_retries: int = Field(default=LLM_MAX_RETRIES, ge=0)
    requests_per_minute: float | None = Field(default=None, gt=0)


class PromptTemplate(InputModel):
    system: str
    user: str


class ExtractionInstructions(InputModel):
    entities: str | None = None
    relations: str | None = None
    preferences: str | None = None
    decisions: str | None = None


class ExtractionPrompts(InputModel):
    entities: PromptTemplate | None = None
    relations: PromptTemplate | None = None
    preferences: PromptTemplate | None = None
    decisions: PromptTemplate | None = None


class ParsedDocument(BaseModel):
    source_id: str
    text: str
    source_version: str | None = None
    chunk_id: str | None = None
    metadata: dict[str, Any] = Field(default_factory=dict)


# --- Retrieval, Citations, Search, Neighbors, Path, Answerability ---


class ScoreParts(BaseModel):
    lexical: float = 0.0
    vector: float = 0.0
    graph: float = 0.0
    recency: float = 0.0
    rerank: float = 0.0
    total: float = 0.0


class RetrievalSeed(BaseModel):
    id: str
    kind: Literal["entity", "passage"] = "entity"
    score: float = 0.0
    method: str = "bm25"


class Subgraph(BaseModel):
    entities: list[Entity] = Field(default_factory=list)
    relations: list[Relation] = Field(default_factory=list)
    preferences: list[Preference] = Field(default_factory=list)
    decisions: list[DecisionTrace] = Field(default_factory=list)


class ContextEvidence(BaseModel):
    source_id: str
    source_version: str | None = None
    chunk_id: str | None = None
    quote: str | None = None


class ContextRecord(BaseModel):
    id: str
    kind: ContextKind
    text: str
    score: float = 0.0
    parts: ScoreParts | None = None
    labels: list[ContextLabel] = Field(default_factory=list)
    evidence: list[ContextEvidence] = Field(default_factory=list)
    citation_index: int | None = None
    metadata: dict[str, Any] = Field(default_factory=dict)


class ContextData(BaseModel):
    records: list[ContextRecord] = Field(default_factory=list)
    token_estimate: int = 0
    truncated: bool = False


class RelationConflict(BaseModel):
    ids: list[str] = Field(default_factory=list)
    reason: str = ""


class RetrievalResult(BaseModel):
    query: str
    context: str = ""
    records: list[ContextRecord] = Field(default_factory=list)
    seeds: list[RetrievalSeed] = Field(default_factory=list)
    subgraph: Subgraph | None = None
    conflicts: list[RelationConflict] = Field(default_factory=list)
    tiers: dict[str, str] = Field(default_factory=dict)
    token_estimate: int = 0
    truncated: bool = False


class UnsupportedSentence(BaseModel):
    sentence: str
    citations: list[int] = Field(default_factory=list)
    reason: str = ""


class CitationReport(BaseModel):
    supported: bool = True
    total_sentences: int = 0
    cited_sentences: int = 0
    invalid_citations: list[int] = Field(default_factory=list)
    unsupported: list[UnsupportedSentence] = Field(default_factory=list)


class SearchPassage(BaseModel):
    source_id: str
    chunk_id: str
    text: str
    score: float = 0.0


class SearchLink(BaseModel):
    relation_id: str
    type: str
    target_id: str


class SearchHit(BaseModel):
    id: str
    kind: Literal["entity", "passage"]
    title: str
    snippet: str = ""
    score: float = 0.0
    links: list[SearchLink] = Field(default_factory=list)


class SearchResult(BaseModel):
    query: str
    hits: list[SearchHit] = Field(default_factory=list)
    passages: list[SearchPassage] = Field(default_factory=list)
    total: int = 0


class EntityMatch(BaseModel):
    entity: Entity
    score: float = 1.0
    matched_on: str = "name"


class Neighbor(BaseModel):
    entity: Entity
    relation: Relation
    direction: Literal["out", "in"]


class NeighborsResult(BaseModel):
    entity_id: str
    neighbors: list[Neighbor] = Field(default_factory=list)
    truncated: bool = False


class ImpactedEntity(BaseModel):
    id: str
    type: str
    name: str
    depth: int = 1
    path: list[str] = Field(default_factory=list)


class ImpactResult(BaseModel):
    target_id: str
    impacted: list[ImpactedEntity] = Field(default_factory=list)


class ChangeImpactResult(BaseModel):
    changed: list[str] = Field(default_factory=list)
    impacted: list[ImpactedEntity] = Field(default_factory=list)


class UnusedFunction(BaseModel):
    id: str
    name: str
    file: str | None = None


class UnusedResult(BaseModel):
    unused: list[UnusedFunction] = Field(default_factory=list)


class ReachedEndpoint(BaseModel):
    id: str
    route: str
    method: str | None = None
    depth: int = 1


class EndpointsResult(BaseModel):
    endpoints: list[ReachedEndpoint] = Field(default_factory=list)


class PathStep(BaseModel):
    from_entity: str
    relation_id: str
    relation_type: str
    to_entity: str


class PathResult(BaseModel):
    from_entity: str
    to_entity: str
    found: bool = False
    steps: list[PathStep] = Field(default_factory=list)


class TermCoverage(BaseModel):
    term: str
    matched: bool = False
    entity_ids: list[str] = Field(default_factory=list)


class MatchedValue(BaseModel):
    term: str
    entity_id: str
    name: str
    score: float = 1.0


class MissingInformation(BaseModel):
    kind: str
    detail: str


class AmbiguousEntity(BaseModel):
    id: str
    name: str
    type: str


class TermAmbiguity(BaseModel):
    term: str
    candidates: list[AmbiguousEntity] = Field(default_factory=list)


class AnswerabilityReport(BaseModel):
    answerable: bool = True
    question: str
    terms: list[TermCoverage] = Field(default_factory=list)
    matched: list[MatchedValue] = Field(default_factory=list)
    missing: list[MissingInformation] = Field(default_factory=list)
    ambiguities: list[TermAmbiguity] = Field(default_factory=list)
    connected: bool = True


class LintIssue(BaseModel):
    severity: Literal["error", "warning", "info"] = "warning"
    code: str
    message: str
    target_id: str | None = None


class Readiness(BaseModel):
    ready: bool = True
    store: str = ""
    namespace: str = ""
    issues: list[LintIssue] = Field(default_factory=list)


class NamespaceInfo(BaseModel):
    namespace: str
    entities: int = 0
    relations: int = 0
    sources: int = 0


class DropNamespaceResult(BaseModel):
    namespace: str
    deleted_nodes: int = 0
    deleted_edges: int = 0


__all__ = [
    "AnswerabilityReport",
    "AmbiguousEntity",
    "Certification",
    "CertificationInput",
    "ChangeImpactResult",
    "CitationReport",
    "CodeFile",
    "CodeIndexResult",
    "CodeLimits",
    "CodeNotice",
    "CodeSkip",
    "CodeTotals",
    "ContextData",
    "ContextEvidence",
    "ContextKind",
    "ContextLabel",
    "ContextRecord",
    "CorrectedPreference",
    "CorrectedRelation",
    "Correction",
    "CypherResult",
    "DecayResult",
    "DecisionStep",
    "DecisionTrace",
    "DecisionTraceInput",
    "DedupeGroup",
    "DedupeResult",
    "DeleteResult",
    "DropNamespaceResult",
    "DuplicateEntityGroup",
    "EndReason",
    "EndpointsResult",
    "Entity",
    "EntityInput",
    "EntityLabel",
    "EntityMatch",
    "EntityRef",
    "EntityRefInput",
    "EntityUpdate",
    "Evidence",
    "EvidenceInput",
    "EvidenceRecord",
    "ExportFacts",
    "Extraction",
    "ExtractionInstructions",
    "ExtractionPrompts",
    "FactsTime",
    "GraphDiff",
    "HeldFact",
    "ImpactedEntity",
    "ImpactResult",
    "InputModel",
    "InsertResult",
    "InsertWarning",
    "JsonValue",
    "LLMConfig",
    "LLM_CONCURRENCY",
    "LLM_MAX_RETRIES",
    "LLM_MAX_TOKENS",
    "LLM_TIMEOUT",
    "LintIssue",
    "MatchedValue",
    "MergeRecord",
    "MergeRewrite",
    "MigrateAttributesResult",
    "MissingInformation",
    "NamespaceInfo",
    "Neighbor",
    "NeighborsResult",
    "Outcome",
    "Page",
    "ParsedDocument",
    "PathResult",
    "PathStep",
    "PlanFilter",
    "PlanNode",
    "PlanOrder",
    "PlanRelation",
    "Preference",
    "PreferenceInput",
    "PromptTemplate",
    "PropertyChange",
    "PruneCriterion",
    "PrunedEntity",
    "PrunedRelation",
    "PruneResult",
    "QueryPlan",
    "QueryResult",
    "QuoteAlignment",
    "QuoteCheck",
    "QuoteDrift",
    "ReachedEndpoint",
    "Readiness",
    "Relation",
    "RelationConflict",
    "RelationInput",
    "RelationLabel",
    "RenameTypeResult",
    "RetrievalResult",
    "RetrievalSeed",
    "RetypeResult",
    "RevisedPreference",
    "RevisedRelation",
    "SchemaViolation",
    "ScoreParts",
    "SearchHit",
    "SearchLink",
    "SearchPassage",
    "SearchResult",
    "SnapshotEdge",
    "SnapshotEnd",
    "SnapshotHeader",
    "SnapshotImport",
    "SnapshotNode",
    "SnapshotRow",
    "SourceDiff",
    "SourceEraseResult",
    "SourceInfo",
    "SourceRetireResult",
    "SourceVersion",
    "Stance",
    "Status",
    "StatusChange",
    "Subgraph",
    "SyncedSource",
    "SyncResult",
    "SyncStatus",
    "TermAmbiguity",
    "TermCoverage",
    "TimelineChange",
    "TimelineEvent",
    "Tombstone",
    "TopInputModel",
    "UnmergeResult",
    "UnsupportedSentence",
    "UnusedFunction",
    "UnusedResult",
    "WaitingSource",
]
