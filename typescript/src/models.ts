export type JsonValue =
  | null
  | boolean
  | number
  | string
  | JsonValue[]
  | { [key: string]: JsonValue };

export type Stance = "preference" | "disinterest";
export type Status = "active" | "completed" | "reversed";
export type Outcome = "created" | "updated" | "unchanged";
export type QuoteAlignment = "exact" | "normalized";
export type EndReason = "ended" | "superseded" | "judge" | "source";
export type TimelineChange =
  | "entity_created"
  | "entity_updated"
  | "relation_added"
  | "relation_updated"
  | "relation_retired"
  | "preference_added"
  | "preference_updated"
  | "preference_retired"
  | "decision_added"
  | "decision_updated"
  | "entity_merged"
  | "entity_retyped"
  | "entity_deleted"
  | "relation_deleted";
export type SyncStatus =
  | "unchanged"
  | "added"
  | "updated"
  | "moved"
  | "removed"
  | "skipped"
  | "failed";
export type PruneCriterion = "min_relevance" | "older_than" | "orphaned" | "retired_source";
export type ContextKind = "passage" | "relation" | "preference" | "decision" | "entity";
export type ContextLabel = "certified" | "conflict" | "unsourced" | "via_hub" | "retired";

export const LLM_TIMEOUT = 120.0;
export const LLM_CONCURRENCY = 4;
export const LLM_MAX_TOKENS = 8192;
export const LLM_MAX_RETRIES = 3;

export interface Evidence {
  source_id: string;
  source_version: string;
  chunk_id?: string | null;
  quote?: string | null;
  start_offset?: number | null;
  end_offset?: number | null;
  confidence?: number | null;
  alignment?: QuoteAlignment | null;
}

export interface EvidenceRecord extends Evidence {
  id: string;
  target_id: string;
  created_at?: string | null;
}

export interface InsertWarning {
  code: string;
  message: string;
  field?: string | null;
  detail?: Record<string, unknown>;
}

export interface SchemaViolation {
  code: string;
  message: string;
  target_type?: string | null;
  target_id?: string | null;
  field?: string | null;
  value?: unknown;
}

export interface Entity {
  id: string;
  type: string;
  name: string;
  aliases: string[];
  external_ids: Record<string, unknown>;
  properties: Record<string, unknown>;
  placeholder: boolean;
  relevance: number;
  created_at?: string | null;
  updated_at?: string | null;
  source_ids: string[];
}

export interface Certification {
  by: string;
  at?: string | null;
  note?: string | null;
}

export interface Correction {
  by?: string | null;
  at?: string | null;
  note?: string | null;
  reason?: string | null;
}

export interface StatusChange {
  from_status?: Status | null;
  to_status: Status;
  at?: string | null;
  reason?: string | null;
}

export interface PropertyChange {
  key: string;
  before?: unknown;
  after?: unknown;
}

export interface Relation {
  id: string;
  from_entity: string;
  type: string;
  to_entity: string;
  properties: Record<string, unknown>;
  evidence: Evidence[];
  event_time?: string | null;
  valid_to?: string | null;
  known_at?: string | null;
  revision: number;
  is_current: boolean;
  invalidated_by?: string | null;
  end_reason?: EndReason | null;
  certified?: Certification | null;
  correction?: Correction | null;
  relevance: number;
  created_at?: string | null;
  updated_at?: string | null;
}

export interface RevisedRelation extends Relation {
  previous_revision?: number | null;
  changes: PropertyChange[];
}

export interface CorrectedRelation {
  relation: Relation;
  revision: number;
  changes: PropertyChange[];
}

export interface Preference {
  id: string;
  subject_entity: string;
  stance: Stance;
  key: string;
  value_entity: string;
  strength: number;
  properties: Record<string, unknown>;
  evidence: Evidence[];
  event_time?: string | null;
  valid_to?: string | null;
  known_at?: string | null;
  revision: number;
  is_current: boolean;
  invalidated_by?: string | null;
  created_at?: string | null;
  updated_at?: string | null;
}

export interface RevisedPreference extends Preference {
  previous_revision?: number | null;
  changes: PropertyChange[];
}

export interface CorrectedPreference {
  preference: Preference;
  revision: number;
  changes: PropertyChange[];
}

export interface DecisionStep {
  order: number;
  relation_id: string;
  note?: string | null;
}

export interface DecisionTrace {
  id: string;
  actor_entity?: string | null;
  title: string;
  summary: string;
  rationale?: string | null;
  status: Status;
  outcome_entity?: string | null;
  alternative_entities: string[];
  steps: DecisionStep[];
  evidence: Evidence[];
  properties: Record<string, unknown>;
  event_time?: string | null;
  known_at?: string | null;
  status_history: StatusChange[];
  created_at?: string | null;
  updated_at?: string | null;
}

export interface MergeRewrite {
  kind: "relation" | "preference" | "decision" | "evidence" | "entity_ref";
  target_id: string;
  field: string;
  old_value: string;
  new_value: string;
}

export interface MergeRecord {
  id: string;
  survivor_id: string;
  absorbed_id: string;
  actor?: string | null;
  note?: string | null;
  reverted: boolean;
  merged_at?: string | null;
  reverted_at?: string | null;
  rewrites: MergeRewrite[];
}

export interface SourceDiff {
  kept: number;
  added: number;
  retired: number;
  kept_ids: string[];
  added_ids: string[];
  retired_ids: string[];
}

export interface SourceVersion {
  id: string;
  source_id: string;
  content_hash: string;
  chunk_count: number;
  event_time?: string | null;
  created_at?: string | null;
  complete: boolean;
  metadata: Record<string, unknown>;
}

export interface SourceInfo {
  source_id: string;
  node_id: string;
  current_version?: string | null;
  version_count: number;
  metadata: Record<string, unknown>;
  created_at?: string | null;
  updated_at?: string | null;
}

export interface QuoteDrift {
  evidence_id: string;
  target_id: string;
  source_id: string;
  old_quote: string;
  status: "missing" | "moved" | "changed";
}

export interface QuoteCheck {
  checked: number;
  exact: number;
  drifted: QuoteDrift[];
}

export interface Tombstone {
  id: string;
  kind: "entity" | "relation" | "preference" | "decision" | "source";
  target_id: string;
  deleted_at: string;
  actor?: string | null;
  reason?: string | null;
}

export interface EntityUpdate {
  id: string;
  changes: PropertyChange[];
}

export interface TimelineEvent {
  change: TimelineChange;
  at?: string | null;
  target_id: string;
  target_type?: string | null;
  summary: string;
  detail: Record<string, unknown>;
}

export interface GraphDiff {
  since?: string | null;
  until?: string | null;
  entities_created: Entity[];
  entities_updated: EntityUpdate[];
  relations_added: Relation[];
  relations_updated: RevisedRelation[];
  relations_retired: Relation[];
  preferences_added: Preference[];
  decisions_added: DecisionTrace[];
  timeline: TimelineEvent[];
  truncated: boolean;
}

export interface HeldFact {
  kind: "relation" | "preference" | "decision" | "entity";
  id: string;
  reason: string;
}

export interface InsertResult {
  source_id?: string | null;
  source_version?: string | null;
  outcome: Outcome;
  entities_created: number;
  entities_updated: number;
  relations_created: number;
  relations_updated: number;
  preferences_created: number;
  decisions_created: number;
  evidence_created: number;
  warnings: InsertWarning[];
  source_diff?: SourceDiff | null;
  tiers: Record<string, string>;
  held: HeldFact[];
}

export interface SyncedSource {
  source_id: string;
  path: string;
  status: SyncStatus;
  source_version?: string | null;
  reason?: string | null;
}

export interface SourceRetireResult {
  source_id: string;
  retired_relations: number;
  retired_preferences: number;
  reversed_decisions: number;
}

export interface SyncResult {
  root: string;
  dry_run: boolean;
  sources: SyncedSource[];
  retired: SourceRetireResult[];
  warnings: InsertWarning[];
}

export interface WaitingSource {
  source_id: string;
  path: string;
  reason: string;
}

export interface CodeLimits {
  max_files: number;
  max_file_bytes: number;
}

export interface CodeSkip {
  path: string;
  reason: string;
}

export interface CodeNotice {
  code: string;
  message: string;
}

export interface CodeFile {
  path: string;
  language: string;
  symbols: number;
  edges: number;
}

export interface CodeTotals {
  files: number;
  symbols: number;
  edges: number;
  skipped: number;
}

export interface CodeIndexResult {
  root: string;
  commit?: string | null;
  files: CodeFile[];
  skipped: CodeSkip[];
  notices: CodeNotice[];
  totals: CodeTotals;
}

export interface UnmergeResult {
  merge_id: string;
  survivor_id: string;
  restored_id: string;
  reverted_rewrites: number;
}

export interface Page<T> {
  items: T[];
  next_cursor?: string | null;
  total?: number | null;
}

export interface DeleteResult {
  deleted: boolean;
  id: string;
  kind: string;
  related_deleted: number;
}

export interface SourceEraseResult extends DeleteResult {
  entities_deleted: number;
  relations_deleted: number;
  evidence_deleted: number;
}

export interface EntityLabel {
  id: string;
  type: string;
  name: string;
}

export interface RelationLabel {
  id: string;
  type: string;
  from_entity: string;
  to_entity: string;
}

export interface PrunedEntity extends EntityLabel {
  criterion: PruneCriterion;
  reason?: string | null;
}

export interface PrunedRelation extends RelationLabel {
  criterion: PruneCriterion;
  reason?: string | null;
}

export interface DecayResult {
  dry_run: boolean;
  updated_entities: number;
  updated_relations: number;
}

export interface PruneResult {
  dry_run: boolean;
  entities: PrunedEntity[];
  relations: PrunedRelation[];
  total_entities: number;
  total_relations: number;
}

export interface DedupeGroup {
  survivor_id: string;
  absorbed_ids: string[];
  reason: string;
}

export interface DedupeResult {
  dry_run: boolean;
  groups: DedupeGroup[];
  merged: number;
}

export interface MigrateAttributesResult {
  dry_run: boolean;
  entity_type: string;
  affected: number;
}

export interface RenameTypeResult {
  old_type: string;
  new_type: string;
  renamed: number;
}

export interface RetypeResult {
  old_id: string;
  new_id: string;
  old_type: string;
  new_type: string;
  rewrites: number;
}

export interface DuplicateEntityGroup {
  type: string;
  entity_ids: string[];
  similarity: number;
  reason: string;
}

export interface CypherResult {
  columns: string[];
  rows: Array<Record<string, unknown>>;
  truncated: boolean;
}

export interface PlanNode {
  var: string;
  label?: string | null;
}

export interface PlanRelation {
  var: string;
  type?: string | null;
  from_var: string;
  to_var: string;
}

export interface PlanFilter {
  var: string;
  field: string;
  op: "eq" | "ne" | "in" | "contains" | "gt" | "gte" | "lt" | "lte";
  value: unknown;
}

export interface PlanOrder {
  var: string;
  field: string;
  desc?: boolean;
}

export interface QueryPlan {
  nodes?: PlanNode[];
  relations?: PlanRelation[];
  filters?: PlanFilter[];
  select?: Array<[string, string]>;
  order_by?: PlanOrder[];
  limit?: number;
}

export interface QueryResult {
  rows: Array<Record<string, unknown>>;
  truncated: boolean;
}

export interface EntityRefInput {
  id: string;
}

export type EntityRef = string | EntityRefInput;

export interface EntityInput {
  id?: string | null;
  type: string;
  name: string;
  aliases?: string[];
  external_ids?: Record<string, unknown>;
  properties?: Record<string, unknown>;
  placeholder?: boolean;
}

export interface EvidenceInput {
  source_id?: string | null;
  source_version?: string | null;
  chunk_id?: string | null;
  quote?: string | null;
  start_offset?: number | null;
  end_offset?: number | null;
  confidence?: number | null;
}

export interface CertificationInput {
  by: string;
  note?: string | null;
}

export interface RelationInput {
  id?: string | null;
  from_entity: EntityRef;
  type: string;
  to_entity: EntityRef;
  properties?: Record<string, unknown>;
  evidence?: EvidenceInput[];
  event_time?: string | null;
  valid_to?: string | null;
  certified?: CertificationInput | null;
}

export interface PreferenceInput {
  id?: string | null;
  subject_entity: EntityRef;
  stance?: Stance;
  key: string;
  value_entity: EntityRef;
  strength?: number;
  properties?: Record<string, unknown>;
  evidence?: EvidenceInput[];
  event_time?: string | null;
}

export interface DecisionTraceInput {
  id?: string | null;
  actor_entity?: EntityRef | null;
  title: string;
  summary?: string;
  rationale?: string | null;
  status?: Status;
  outcome_entity?: EntityRef | null;
  alternative_entities?: EntityRef[];
  steps?: DecisionStep[];
  evidence?: EvidenceInput[];
  properties?: Record<string, unknown>;
  event_time?: string | null;
}

export interface Extraction {
  entities: EntityInput[];
  relations: RelationInput[];
  preferences: PreferenceInput[];
  decisions: DecisionTraceInput[];
}

export interface ExportFacts extends Extraction {
  namespace?: string | null;
  exported_at?: string | null;
  schema_version?: string | null;
}

export interface SnapshotHeader {
  kind: "header";
  format_version: number;
  namespace: string;
  exported_at?: string | null;
}

export interface SnapshotNode {
  kind: "node";
  label: string;
  id: string;
  props: Record<string, unknown>;
  extra_label?: string | null;
}

export interface SnapshotEdge {
  kind: "edge";
  type: string;
  from_label: string;
  from_id: string;
  to_label: string;
  to_id: string;
  props: Record<string, unknown>;
}

export interface SnapshotEnd {
  kind: "end";
  nodes: number;
  edges: number;
}

export type SnapshotRow = SnapshotHeader | SnapshotNode | SnapshotEdge | SnapshotEnd;

export interface SnapshotImport {
  namespace: string;
  nodes: number;
  edges: number;
}

export interface LLMConfig {
  provider: string;
  model: string;
  api_key?: string | null;
  base_url?: string | null;
  timeout?: number;
  concurrency?: number;
  max_tokens?: number;
  max_retries?: number;
  requests_per_minute?: number | null;
}

export interface PromptTemplate {
  system: string;
  user: string;
}

export interface ExtractionInstructions {
  entities?: string | null;
  relations?: string | null;
  preferences?: string | null;
  decisions?: string | null;
}

export interface ExtractionPrompts {
  entities?: PromptTemplate | null;
  relations?: PromptTemplate | null;
  preferences?: PromptTemplate | null;
  decisions?: PromptTemplate | null;
}

export interface ParsedDocument {
  source_id: string;
  text: string;
  source_version?: string | null;
  chunk_id?: string | null;
  metadata: Record<string, unknown>;
}

export interface ScoreParts {
  lexical: number;
  vector: number;
  graph: number;
  recency: number;
  rerank: number;
  total: number;
}

export interface RetrievalSeed {
  id: string;
  kind: "entity" | "passage";
  score: number;
  method: string;
}

export interface Subgraph {
  entities: Entity[];
  relations: Relation[];
  preferences: Preference[];
  decisions: DecisionTrace[];
}

export interface ContextEvidence {
  source_id: string;
  source_version?: string | null;
  chunk_id?: string | null;
  quote?: string | null;
}

export interface ContextRecord {
  id: string;
  kind: ContextKind;
  text: string;
  score: number;
  parts?: ScoreParts | null;
  labels: ContextLabel[];
  evidence: ContextEvidence[];
  citation_index?: number | null;
  metadata: Record<string, unknown>;
}

export interface ContextData {
  records: ContextRecord[];
  token_estimate: number;
  truncated: boolean;
}

export interface RelationConflict {
  ids: string[];
  reason: string;
}

export interface RetrievalResult {
  query: string;
  context: string;
  records: ContextRecord[];
  seeds: RetrievalSeed[];
  subgraph?: Subgraph | null;
  conflicts: RelationConflict[];
  tiers: Record<string, string>;
  token_estimate: number;
  truncated: boolean;
}

export interface UnsupportedSentence {
  sentence: string;
  citations: number[];
  reason: string;
}

export interface CitationReport {
  supported: boolean;
  total_sentences: number;
  cited_sentences: number;
  invalid_citations: number[];
  unsupported: UnsupportedSentence[];
}

export interface SearchPassage {
  source_id: string;
  chunk_id: string;
  text: string;
  score: number;
}

export interface SearchLink {
  relation_id: string;
  type: string;
  target_id: string;
}

export interface SearchHit {
  id: string;
  kind: "entity" | "passage";
  title: string;
  snippet: string;
  score: number;
  links: SearchLink[];
}

export interface SearchResult {
  query: string;
  hits: SearchHit[];
  passages: SearchPassage[];
  total: number;
}

export interface EntityMatch {
  entity: Entity;
  score: number;
  matched_on: string;
}

export interface Neighbor {
  entity: Entity;
  relation: Relation;
  direction: "out" | "in";
}

export interface NeighborsResult {
  entity_id: string;
  neighbors: Neighbor[];
  truncated: boolean;
}

export interface ImpactedEntity {
  id: string;
  type: string;
  name: string;
  depth: number;
  path: string[];
}

export interface ImpactResult {
  target_id: string;
  impacted: ImpactedEntity[];
}

export interface ChangeImpactResult {
  changed: string[];
  impacted: ImpactedEntity[];
}

export interface UnusedFunction {
  id: string;
  name: string;
  file?: string | null;
}

export interface UnusedResult {
  unused: UnusedFunction[];
}

export interface ReachedEndpoint {
  id: string;
  route: string;
  method?: string | null;
  depth: number;
}

export interface EndpointsResult {
  endpoints: ReachedEndpoint[];
}

export interface PathStep {
  from_entity: string;
  relation_id: string;
  relation_type: string;
  to_entity: string;
}

export interface PathResult {
  from_entity: string;
  to_entity: string;
  found: boolean;
  steps: PathStep[];
}

export interface TermCoverage {
  term: string;
  matched: boolean;
  entity_ids: string[];
}

export interface MatchedValue {
  term: string;
  entity_id: string;
  name: string;
  score: number;
}

export interface MissingInformation {
  kind: string;
  detail: string;
}

export interface AmbiguousEntity {
  id: string;
  name: string;
  type: string;
}

export interface TermAmbiguity {
  term: string;
  candidates: AmbiguousEntity[];
}

export interface AnswerabilityReport {
  answerable: boolean;
  question: string;
  terms: TermCoverage[];
  matched: MatchedValue[];
  missing: MissingInformation[];
  ambiguities: TermAmbiguity[];
  connected: boolean;
}

export interface LintIssue {
  severity: "error" | "warning" | "info";
  code: string;
  message: string;
  target_id?: string | null;
}

export interface Readiness {
  ready: boolean;
  store: string;
  namespace: string;
  issues: LintIssue[];
}

export interface NamespaceInfo {
  namespace: string;
  entities: number;
  relations: number;
  sources: number;
}

export interface DropNamespaceResult {
  namespace: string;
  deleted_nodes: number;
  deleted_edges: number;
}
