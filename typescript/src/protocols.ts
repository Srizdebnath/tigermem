import type { CypherResult, Extraction, JsonValue, ParsedDocument } from "./models.js";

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
  runCypher(
    query: string,
    params?: Record<string, unknown> | null,
    options?: { timeoutMs?: number | null; maxRows?: number | null },
  ): Promise<unknown[] | Record<string, unknown>>;
  getNode(ns: string, label: string, id: string): Promise<Record<string, unknown> | null>;
  nodeExists(ns: string, label: string, id: string): Promise<boolean>;
  lockNode<T>(ns: string, label: string, id: string, fn: () => Promise<T>): Promise<T>;
  upsertNode(
    ns: string,
    label: string,
    id: string,
    props?: Record<string, unknown> | null,
    extraLabel?: string | null,
  ): Promise<Record<string, unknown>>;
  upsertNodes(
    ns: string,
    nodes: Array<{
      label: string;
      id: string;
      props?: Record<string, unknown> | null;
      extra_label?: string | null;
    }>,
  ): Promise<number>;
  removeNodeLabel(ns: string, label: string, id: string, dropLabel: string): Promise<boolean>;
  matchNodes(
    ns: string,
    options?: {
      label?: string | undefined;
      where?: Record<string, unknown> | undefined;
      idGt?: string | undefined;
      skip?: number | undefined;
      limit?: number | undefined;
    },
  ): Promise<Array<Record<string, unknown>>>;
  countNodesInNs(ns: string, label?: string): Promise<number>;
  countEdgeVersionsInNs(ns: string): Promise<number>;
  countNodesByNs(label?: string): Promise<Record<string, number>>;
  deleteNode(ns: string, label: string, id: string): Promise<boolean>;
  deleteNodes(ns: string, label: string, ids: string[]): Promise<number>;
  deleteNodesBy(
    ns: string,
    options?: { label?: string | undefined; where?: Record<string, unknown> | undefined },
  ): Promise<number>;
  createEdge(
    ns: string,
    edgeType: string,
    edgeId: string,
    fromLabel: string,
    fromId: string,
    toLabel: string,
    toId: string,
    props?: Record<string, unknown> | null,
    options?: { revision?: number | undefined; isCurrent?: boolean | undefined },
  ): Promise<Record<string, unknown>>;
  createEdges(
    ns: string,
    edges: Array<{
      type: string;
      id: string;
      from_label: string;
      from_id: string;
      to_label: string;
      to_id: string;
      props?: Record<string, unknown> | null;
      revision?: number;
      is_current?: boolean;
    }>,
  ): Promise<number>;
  getCurrentEdge(ns: string, id: string): Promise<Record<string, unknown> | null>;
  listEdgeVersions(ns: string, id: string): Promise<Array<Record<string, unknown>>>;
  updateCurrentEdge(
    ns: string,
    id: string,
    props: Record<string, unknown>,
    isCurrent?: boolean,
  ): Promise<Record<string, unknown> | null>;
  deleteEdges(ns: string, id: string, revisions?: number[]): Promise<number>;
  matchEdges(
    ns: string,
    options?: {
      fromLabel?: string | undefined;
      toLabel?: string | undefined;
      edgeType?: string | undefined;
      fromId?: string | undefined;
      toId?: string | undefined;
      currentOnly?: boolean | undefined;
      where?: Record<string, unknown> | undefined;
      idGt?: string | undefined;
      skip?: number | undefined;
      limit?: number | undefined;
    },
  ): Promise<Array<Record<string, unknown>>>;
  countEdgesByNs(currentOnly?: boolean): Promise<Record<string, number>>;
  childNodes(
    ns: string,
    parentLabel: string,
    parentId: string,
    edgeType: string,
    childLabel: string,
  ): Promise<Array<Record<string, unknown>>>;
  deleteEdgesTouchingByType(
    ns: string,
    nodeId: string,
    edgeType: string,
    label?: string,
  ): Promise<number>;
}

export interface GraphStore extends GraphPrimitives {
  initialize(): Promise<void>;
  close?(): Promise<void>;
  transaction<T>(fn: () => Promise<T>): Promise<T>;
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
