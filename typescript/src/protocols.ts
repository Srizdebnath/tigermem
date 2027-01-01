import type { CypherResult, Extraction, JsonValue, ParsedDocument } from "./models.ts";

export type EmbeddingVectors = number[][];
export type RerankScores = number[];

export interface StorePlan {
  relation: boolean;
  where: Array<[string, string, string, string | string[]]>;
  select: Array<[string, string]>;
  order_by: Array<[string, string, boolean]>;
  limit: number;
}

export interface LLMClient {
  generate<T>(params: { system: string; user: string; output: unknown }): Promise<T>;
}

export interface Extractor {
  extract(document: ParsedDocument): Promise<Extraction>;
}

export interface Embedder {
  embed(texts: string[]): Promise<EmbeddingVectors>;
}

export interface Reranker {
  score(query: string, texts: string[]): Promise<RerankScores>;
}

export interface Provider extends LLMClient, Embedder {
  rerank(query: string, texts: string[]): Promise<RerankScores>;
}

export interface MatchNodesOptions {
  equals?: Record<string, unknown> | null;
  any_of?: Record<string, unknown> | null;
  skip?: number;
  limit?: number;
  id_gt?: string | null;
}

export interface MatchEdgesOptions {
  from_label: string;
  to_label?: string | null;
  type?: string | null;
  from_id?: string | null;
  to_id?: string | null;
  from_in?: string[] | null;
  to_in?: string[] | null;
  current_only?: boolean;
  equals?: Record<string, unknown> | null;
  skip?: number;
  limit?: number;
  id_gt?: string | null;
}

export interface RunCypherOptions {
  timeout?: number | null;
  max_rows?: number | null;
}

export interface GraphPrimitives {
  run_cypher(
    query: string,
    params?: Record<string, JsonValue> | null,
    options?: RunCypherOptions,
  ): Promise<CypherResult>;
  get_node(ns: string, label: string, id: string): Promise<Record<string, unknown> | null>;
  node_exists(ns: string, label: string, id: string): Promise<boolean>;
  lock_node(ns: string, label: string, id: string): Promise<void>;
  upsert_node(
    ns: string,
    label: string,
    id: string,
    props: Record<string, unknown>,
    options?: { extra_label?: string | null },
  ): Promise<void>;
  upsert_nodes(
    ns: string,
    label: string,
    rows: Array<[string, Record<string, unknown>]>,
    options?: { extra_label?: string | null },
  ): Promise<void>;
  remove_node_label(ns: string, label: string, id: string, dropLabel: string): Promise<void>;
  match_nodes(ns: string, label: string, options?: MatchNodesOptions): Promise<Array<Record<string, unknown>>>;
  count_nodes_in_ns(ns: string, label: string): Promise<number>;
  count_edge_versions_in_ns(ns: string): Promise<Map<string, number>>;
  count_nodes_by_ns(label: string): Promise<Record<string, number>>;
  delete_node(ns: string, label: string, id: string): Promise<void>;
  delete_nodes(ns: string, label: string, ids: string[]): Promise<void>;
  delete_nodes_by(ns: string, label: string, options: { equals: Record<string, unknown> }): Promise<number>;
  create_edge(
    ns: string,
    type: string,
    fromLabel: string,
    fromId: string,
    toLabel: string,
    toId: string,
    props: Record<string, unknown>,
  ): Promise<boolean>;
  create_edges(
    ns: string,
    fromLabel: string,
    toLabel: string,
    rows: Array<[string, string, string, Record<string, unknown>]>,
  ): Promise<void>;
  get_current_edge(ns: string, id: string): Promise<Record<string, unknown> | null>;
  list_edge_versions(ns: string, id: string): Promise<Array<Record<string, unknown>>>;
  update_current_edge(ns: string, id: string, props: Record<string, unknown>): Promise<void>;
  delete_edges(ns: string, id: string, revisions?: number[] | null): Promise<number>;
  match_edges(ns: string, options: MatchEdgesOptions): Promise<Array<Record<string, unknown>>>;
  count_edges_by_ns(
    fromLabel: string,
    toLabel: string,
    options?: { current_only?: boolean },
  ): Promise<Record<string, number>>;
  child_nodes(
    ns: string,
    parentLabel: string,
    parentId: string,
    edgeType: string,
    childLabel: string,
  ): Promise<Array<Record<string, unknown>>>;
  delete_edges_touching_by_type(ns: string, label: string, id: string, type: string): Promise<void>;
}

export interface GraphStore extends GraphPrimitives {
  initialize(): Promise<void>;
  transaction<T>(fn: (tx: GraphPrimitives) => Promise<T>): Promise<T>;
}

export const STORE_METHODS = [
  "run_cypher",
  "get_node",
  "node_exists",
  "lock_node",
  "upsert_node",
  "upsert_nodes",
  "remove_node_label",
  "match_nodes",
  "count_nodes_in_ns",
  "count_edge_versions_in_ns",
  "count_nodes_by_ns",
  "delete_node",
  "delete_nodes",
  "delete_nodes_by",
  "create_edge",
  "create_edges",
  "get_current_edge",
  "list_edge_versions",
  "update_current_edge",
  "delete_edges",
  "match_edges",
  "count_edges_by_ns",
  "child_nodes",
  "delete_edges_touching_by_type",
  "initialize",
  "transaction",
] as const;
