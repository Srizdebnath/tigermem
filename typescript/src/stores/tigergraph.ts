// Real TigerGraph Savanna Cloud GraphStore for TypeScript (@tigermem/sdk).

import {
  type DocObject,
  type EdgeRecord,
  type NodeRecord,
  StoreError,
  assertReadOnlyCypher,
  decodeDoc,
  edgeKey,
  encodeDoc,
  matchProps,
  nodePk,
  parseNodePk,
} from "./docRows.js";
import { TigerGraphHTTPClient, type TigerGraphHTTPConfig } from "./tgHttp.js";

function vertexAttrs(
  ns: string,
  label: string,
  nodeId: string,
  props?: DocObject | null,
  extraLabel?: string | null,
) {
  return {
    ns: { value: ns },
    label: { value: label },
    extra_label: { value: extraLabel ?? "" },
    node_id: { value: nodeId },
    doc: { value: encodeDoc(props, "props") },
  };
}

function edgeAttrs(
  ns: string,
  edgeType: string,
  edgeId: string,
  revision: number,
  isCurrent: boolean,
  fromLabel: string,
  toLabel: string,
  props?: DocObject | null,
) {
  return {
    edge_key: { value: edgeKey(edgeId, revision) },
    ns: { value: ns },
    edge_type: { value: edgeType },
    edge_id: { value: edgeId },
    revision: { value: revision },
    is_current: { value: isCurrent },
    from_label: { value: fromLabel },
    to_label: { value: toLabel },
    doc: { value: encodeDoc(props, "props") },
  };
}

function decodeTgNode(item: Record<string, unknown>): NodeRecord {
  const attrs = (item.attributes ?? item) as Record<string, unknown>;
  const pk = String(item.v_id ?? attrs.pk ?? "");
  let ns = String(attrs.ns ?? "");
  let label = String(attrs.label ?? "");
  let nodeId = String(attrs.node_id ?? "");
  if (pk && (!ns || !label || !nodeId)) {
    [ns, label, nodeId] = parseNodePk(pk);
  }
  const extra = String(attrs.extra_label ?? "");
  return {
    pk: pk || nodePk(ns, label, nodeId),
    ns,
    label,
    extra_label: extra === "" ? null : extra,
    id: nodeId,
    properties: decodeDoc(attrs.doc, `TMNode(${pk || nodeId})`),
  };
}

function splitTgPk(pk: string): [string, string, string] {
  if (pk.includes("\x1f")) return parseNodePk(pk);
  const first = pk.indexOf(",");
  if (first !== -1) {
    const second = pk.indexOf(",", first + 1);
    if (second !== -1)
      return [pk.slice(0, first), pk.slice(first + 1, second), pk.slice(second + 1)];
  }
  return ["", "", pk];
}

function decodeTgEdge(item: Record<string, unknown>): EdgeRecord {
  const attrs = (item.attributes ?? item) as Record<string, unknown>;
  const ek = String(attrs.edge_key ?? item.discriminator ?? "");
  // GSQL query output uses from_id/to_id; direct RESTPP edge reads use v_id1/v_id2.
  const fromPk = String(item.from_id ?? item.v_id1 ?? "");
  const toPk = String(item.to_id ?? item.v_id2 ?? "");
  let fromNs = "";
  let fromLabelPk = "";
  let fromId = "";
  let toLabelPk = "";
  let toId = "";
  if (fromPk) [fromNs, fromLabelPk, fromId] = splitTgPk(fromPk);
  if (toPk) [, toLabelPk, toId] = splitTgPk(toPk);
  const edgeId = String(attrs.edge_id ?? "");
  const revision = Number(attrs.revision ?? 1);
  return {
    edge_key: ek || edgeKey(edgeId, revision),
    ns: String(attrs.ns ?? fromNs),
    type: String(attrs.edge_type ?? ""),
    id: edgeId,
    revision,
    is_current: Boolean(attrs.is_current),
    from_label: String(attrs.from_label ?? fromLabelPk),
    from_id: fromId || String(attrs.from_id ?? ""),
    to_label: String(attrs.to_label ?? toLabelPk),
    to_id: toId || String(attrs.to_id ?? ""),
    properties: decodeDoc(attrs.doc, `TMEdge(${ek || edgeId})`),
  };
}

function extractList(resp: Record<string, unknown>, key: string): Array<Record<string, unknown>> {
  const results = resp.results;
  if (Array.isArray(results)) {
    for (const entry of results) {
      if (
        entry &&
        typeof entry === "object" &&
        Array.isArray((entry as Record<string, unknown>)[key])
      ) {
        return (entry as Record<string, unknown>)[key] as Array<Record<string, unknown>>;
      }
    }
  }
  return [];
}

function extractValue<T>(resp: Record<string, unknown>, key: string, fallback: T): T {
  const results = resp.results;
  if (Array.isArray(results)) {
    for (const entry of results) {
      if (entry && typeof entry === "object" && key in (entry as Record<string, unknown>)) {
        return (entry as Record<string, unknown>)[key] as T;
      }
    }
  }
  return fallback;
}

const TIGERVECTOR_MARKERS = [
  "tm_vector_search",
  "vectordistance",
  "vectorsearch",
  "embedding",
  "unknown attribute",
  "attribute does not exist",
  "not installed",
];

function validateVector(vec: readonly number[], field = "embedding"): number[] {
  if (!Array.isArray(vec) || vec.length === 0) {
    throw new StoreError(`${field} must be a non-empty array of numbers.`, {
      code: "invalid_input",
    });
  }
  return vec.map((x) => Number(x));
}

function isTigerVectorConfigError(err: StoreError): boolean {
  if (err.code === "database_not_found") return true;
  const msg = err.message.toLowerCase();
  return TIGERVECTOR_MARKERS.some((m) => msg.includes(m));
}

export interface VectorSearchResult {
  node_id: string;
  label: string;
  score: number;
  hop: number;
  properties: DocObject;
}

export class TigerGraphStore {
  readonly AUTO_COMMIT = true;
  private readonly http: TigerGraphHTTPClient;
  private readonly batchSize: number;
  private closed = false;
  private txActive = false;
  private txVertices = new Map<string, ReturnType<typeof vertexAttrs>>();
  private txEdges: Array<[string, string, ReturnType<typeof edgeAttrs>]> = [];

  constructor(config: TigerGraphHTTPConfig & { batchSize?: number }) {
    this.http = new TigerGraphHTTPClient(config);
    this.batchSize = Math.max(1, config.batchSize ?? 500);
  }

  private ensureOpen(): void {
    if (this.closed) {
      throw new StoreError("TigerGraphStore is closed.", { code: "store_closed" });
    }
  }

  private async flushPayload(
    vertices: Map<string, ReturnType<typeof vertexAttrs>>,
    edges: Array<[string, string, ReturnType<typeof edgeAttrs>]>,
  ): Promise<void> {
    const payload: Record<string, unknown> = {};
    if (vertices.size > 0) {
      payload.vertices = { TMNode: Object.fromEntries(vertices.entries()) };
    }
    if (edges.length > 0) {
      const edgeMap: Record<string, { TMEdge: { TMNode: Record<string, unknown> } }> = {};
      for (const [fromPk, toPk, attrs] of edges) {
        if (!edgeMap[fromPk]) {
          edgeMap[fromPk] = { TMEdge: { TMNode: {} } };
        }
        edgeMap[fromPk].TMEdge.TMNode[toPk] = attrs;
      }
      payload.edges = { TMNode: edgeMap };
    }
    if (Object.keys(payload).length > 0) {
      await this.http.upsertGraph(payload, true, "all");
    }
  }

  async initialize(): Promise<void> {
    this.ensureOpen();
    await this.http.restppEcho();
    const resp = await this.http.runQuery("tm_schema_version");
    const ver = extractValue<number | null>(resp, "schema_version", null);
    if (ver === null) {
      throw new StoreError("TigerMem GSQL queries are not installed on the target graph.", {
        code: "schema_outdated",
        hint: "Install gsql/schema.gsql and gsql/queries/*.gsql before calling initialize().",
      });
    }
  }

  async close(): Promise<void> {
    if (this.closed) return;
    this.txVertices.clear();
    this.txEdges = [];
    this.txActive = false;
    this.closed = true;
  }

  async transaction<T>(fn: () => Promise<T>): Promise<T> {
    this.ensureOpen();
    const nested = this.txActive;
    if (!nested) {
      this.txActive = true;
      this.txVertices = new Map();
      this.txEdges = [];
    }
    try {
      const result = await fn();
      if (!nested) {
        const verts = new Map(this.txVertices);
        const edges = [...this.txEdges];
        this.txVertices.clear();
        this.txEdges = [];
        this.txActive = false;
        if (verts.size > 0 || edges.length > 0) {
          await this.flushPayload(verts, edges);
        }
      }
      return result;
    } catch (err) {
      if (!nested) {
        this.txVertices.clear();
        this.txEdges = [];
        this.txActive = false;
      }
      throw err;
    }
  }

  async getNode(ns: string, label: string, nodeId: string): Promise<NodeRecord | null> {
    this.ensureOpen();
    const pk = nodePk(ns, label, nodeId);
    const buffered = this.txActive ? this.txVertices.get(pk) : undefined;
    if (buffered) {
      return decodeTgNode({
        v_id: pk,
        attributes: {
          ns: buffered.ns.value,
          label: buffered.label.value,
          extra_label: buffered.extra_label.value,
          node_id: buffered.node_id.value,
          doc: buffered.doc.value,
        },
      });
    }
    const raw = await this.http.getVertex("TMNode", pk);
    if (raw === null) return null;
    return decodeTgNode(raw);
  }

  async nodeExists(ns: string, label: string, nodeId: string): Promise<boolean> {
    return (await this.getNode(ns, label, nodeId)) !== null;
  }

  async lockNode<T>(ns: string, label: string, nodeId: string, fn: () => Promise<T>): Promise<T> {
    this.ensureOpen();
    nodePk(ns, label, nodeId);
    return fn();
  }

  async upsertNode(
    ns: string,
    label: string,
    nodeId: string,
    props?: DocObject | null,
    extraLabel?: string | null,
  ): Promise<NodeRecord> {
    this.ensureOpen();
    const pk = nodePk(ns, label, nodeId);
    const attrs = vertexAttrs(ns, label, nodeId, props, extraLabel);
    if (this.txActive) {
      this.txVertices.set(pk, attrs);
    } else {
      await this.flushPayload(new Map([[pk, attrs]]), []);
    }
    return {
      pk,
      ns,
      label,
      extra_label: extraLabel || null,
      id: nodeId,
      properties: decodeDoc(attrs.doc.value, `TMNode(${pk})`),
    };
  }

  async upsertNodes(
    ns: string,
    nodes: Array<{
      label: string;
      id: string;
      props?: DocObject | null;
      extra_label?: string | null;
    }>,
  ): Promise<number> {
    this.ensureOpen();
    if (nodes.length === 0) return 0;
    const entries = nodes.map(
      (n) =>
        [
          nodePk(ns, n.label, n.id),
          vertexAttrs(ns, n.label, n.id, n.props, n.extra_label),
        ] as const,
    );
    if (this.txActive) {
      for (const [pk, attrs] of entries) this.txVertices.set(pk, attrs);
    } else {
      for (let i = 0; i < entries.length; i += this.batchSize) {
        await this.flushPayload(new Map(entries.slice(i, i + this.batchSize)), []);
      }
    }
    return entries.length;
  }

  async removeNodeLabel(
    ns: string,
    label: string,
    nodeId: string,
    extraLabel: string,
  ): Promise<boolean> {
    this.ensureOpen();
    const existing = await this.getNode(ns, label, nodeId);
    if (!existing || existing.extra_label !== extraLabel) return false;
    await this.upsertNode(ns, existing.label, existing.id, existing.properties, "");
    return true;
  }

  async matchNodes(
    ns: string,
    opts: { label?: string; where?: DocObject; idGt?: string; skip?: number; limit?: number } = {},
  ): Promise<NodeRecord[]> {
    this.ensureOpen();
    const limit = opts.limit ?? 1000;
    if (limit <= 0) return [];
    const resp = await this.http.runQuery("tm_match_nodes", {
      ns_filter: ns,
      label_filter: opts.label ?? "",
      id_gt: opts.idGt ?? "",
      skip_n: Math.max(0, opts.skip ?? 0),
      limit_n: Math.max(1, limit),
    });
    return extractList(resp, "nodes")
      .map(decodeTgNode)
      .filter((n) => matchProps(n.properties, opts.where))
      .slice(0, limit);
  }

  async countNodesInNs(ns: string, label?: string): Promise<number> {
    this.ensureOpen();
    const resp = await this.http.runQuery("tm_count_nodes", {
      ns_filter: ns,
      label_filter: label ?? "",
    });
    return Number(extractValue(resp, "cnt", extractValue(resp, "count", 0)));
  }

  async countNodesByNs(label?: string): Promise<Record<string, number>> {
    this.ensureOpen();
    const resp = await this.http.runQuery("tm_count_nodes", {
      ns_filter: "",
      label_filter: label ?? "",
    });
    const byNs = extractValue<Record<string, number>>(resp, "by_ns", {});
    return Object.fromEntries(Object.entries(byNs).map(([k, v]) => [k, Number(v)]));
  }

  async deleteNode(ns: string, label: string, nodeId: string): Promise<boolean> {
    this.ensureOpen();
    const pk = nodePk(ns, label, nodeId);
    const resp = await this.http.runQuery("tm_delete_nodes_batch", { pks: [pk] });
    return Number(extractValue(resp, "deleted", 0)) > 0;
  }

  async deleteNodes(ns: string, label: string, nodeIds: string[]): Promise<number> {
    this.ensureOpen();
    if (nodeIds.length === 0) return 0;
    const pks = nodeIds.map((id) => nodePk(ns, label, id));
    let total = 0;
    for (let i = 0; i < pks.length; i += this.batchSize) {
      const resp = await this.http.runQuery("tm_delete_nodes_batch", {
        pks: pks.slice(i, i + this.batchSize),
      });
      total += Number(extractValue(resp, "deleted", 0));
    }
    return total;
  }

  async deleteNodesBy(
    ns: string,
    opts: { label?: string; where?: DocObject } = {},
  ): Promise<number> {
    this.ensureOpen();
    const nodes = await this.matchNodes(ns, {
      ...(opts.label !== undefined ? { label: opts.label } : {}),
      ...(opts.where !== undefined ? { where: opts.where } : {}),
      limit: 100_000,
    });
    if (nodes.length === 0) return 0;
    const pks = nodes.map((n) => n.pk);
    let total = 0;
    for (let i = 0; i < pks.length; i += this.batchSize) {
      const resp = await this.http.runQuery("tm_delete_nodes_batch", {
        pks: pks.slice(i, i + this.batchSize),
      });
      total += Number(extractValue(resp, "deleted", 0));
    }
    return total;
  }

  async createEdge(
    ns: string,
    edgeType: string,
    edgeId: string,
    fromLabel: string,
    fromId: string,
    toLabel: string,
    toId: string,
    props?: DocObject | null,
    opts: { revision?: number; isCurrent?: boolean } = {},
  ): Promise<EdgeRecord> {
    this.ensureOpen();
    const revision = opts.revision ?? 1;
    const isCurrent = opts.isCurrent ?? true;
    const fromPk = nodePk(ns, fromLabel, fromId);
    const toPk = nodePk(ns, toLabel, toId);
    const attrs = edgeAttrs(ns, edgeType, edgeId, revision, isCurrent, fromLabel, toLabel, props);
    const payloadEdges: Array<[string, string, ReturnType<typeof edgeAttrs>]> = [];
    if (isCurrent) {
      const prior = await this.listEdgeVersions(ns, edgeId);
      for (const v of prior) {
        if (v.is_current && v.revision !== revision) {
          const oldFromPk = nodePk(ns, v.from_label, v.from_id);
          const oldToPk = nodePk(ns, v.to_label, v.to_id);
          const oldAttrs = edgeAttrs(
            ns,
            v.type,
            v.id,
            v.revision,
            false,
            v.from_label,
            v.to_label,
            v.properties,
          );
          payloadEdges.push([oldFromPk, oldToPk, oldAttrs]);
        }
      }
    }
    payloadEdges.push([fromPk, toPk, attrs]);
    if (this.txActive) {
      this.txEdges.push(...payloadEdges);
    } else {
      await this.flushPayload(new Map(), payloadEdges);
    }
    return {
      edge_key: attrs.edge_key.value,
      ns,
      type: edgeType,
      id: edgeId,
      revision,
      is_current: isCurrent,
      from_label: fromLabel,
      from_id: fromId,
      to_label: toLabel,
      to_id: toId,
      properties: decodeDoc(attrs.doc.value, `TMEdge(${attrs.edge_key.value})`),
    };
  }

  async createEdges(
    ns: string,
    edges: Array<{
      type: string;
      id: string;
      from_label: string;
      from_id: string;
      to_label: string;
      to_id: string;
      props?: DocObject | null;
      revision?: number;
      is_current?: boolean;
    }>,
  ): Promise<number> {
    this.ensureOpen();
    if (edges.length === 0) return 0;
    const items: Array<[string, string, ReturnType<typeof edgeAttrs>]> = edges.map((e) => [
      nodePk(ns, e.from_label, e.from_id),
      nodePk(ns, e.to_label, e.to_id),
      edgeAttrs(
        ns,
        e.type,
        e.id,
        e.revision ?? 1,
        e.is_current ?? true,
        e.from_label,
        e.to_label,
        e.props,
      ),
    ]);
    if (this.txActive) {
      this.txEdges.push(...items);
    } else {
      for (let i = 0; i < items.length; i += this.batchSize) {
        await this.flushPayload(new Map(), items.slice(i, i + this.batchSize));
      }
    }
    return items.length;
  }

  async getCurrentEdge(ns: string, edgeId: string): Promise<EdgeRecord | null> {
    this.ensureOpen();
    const versions = (await this.listEdgeVersions(ns, edgeId)).filter((v) => v.is_current);
    versions.sort((a, b) => b.revision - a.revision);
    return versions[0] ?? null;
  }

  async listEdgeVersions(ns: string, edgeId: string): Promise<EdgeRecord[]> {
    this.ensureOpen();
    const resp = await this.http.runQuery("tm_get_edge_versions", {
      ns_filter: ns,
      target_edge_id: edgeId,
    });
    return extractList(resp, "versions")
      .map(decodeTgEdge)
      .sort((a, b) => a.revision - b.revision);
  }

  async updateCurrentEdge(
    ns: string,
    edgeId: string,
    props: DocObject,
    isCurrent?: boolean,
  ): Promise<EdgeRecord | null> {
    this.ensureOpen();
    const cur = await this.getCurrentEdge(ns, edgeId);
    if (!cur) return null;
    return this.createEdge(
      ns,
      cur.type,
      cur.id,
      cur.from_label,
      cur.from_id,
      cur.to_label,
      cur.to_id,
      { ...cur.properties, ...props },
      { revision: cur.revision, isCurrent: isCurrent ?? cur.is_current },
    );
  }

  async deleteEdges(ns: string, edgeId: string, revisions?: number[]): Promise<number> {
    this.ensureOpen();
    const resp = await this.http.runQuery("tm_delete_edges_by_id", {
      ns_filter: ns,
      target_edge_id: edgeId,
      revisions: revisions ?? [],
    });
    return Number(extractValue(resp, "deleted", 0));
  }

  async matchEdges(
    ns: string,
    opts: {
      fromLabel?: string;
      toLabel?: string;
      edgeType?: string;
      fromId?: string;
      toId?: string;
      currentOnly?: boolean;
      where?: DocObject;
      idGt?: string;
      skip?: number;
      limit?: number;
    } = {},
  ): Promise<EdgeRecord[]> {
    this.ensureOpen();
    const limit = opts.limit ?? 1000;
    if (limit <= 0) return [];
    const skip = opts.skip ?? 0;
    if (opts.fromId && opts.fromLabel) {
      const fromPk = nodePk(ns, opts.fromLabel, opts.fromId);
      const rawEdges = await this.http.getEdgesFrom("TMNode", fromPk, "TMEdge");
      const out: EdgeRecord[] = [];
      let skipped = 0;
      for (const raw of rawEdges) {
        const edge = decodeTgEdge(raw);
        if (edge.ns !== ns) continue;
        if (opts.toLabel && edge.to_label !== opts.toLabel) continue;
        if (opts.edgeType && edge.type !== opts.edgeType) continue;
        if (opts.toId && edge.to_id !== opts.toId) continue;
        if ((opts.currentOnly ?? true) && !edge.is_current) continue;
        if (opts.idGt && edge.id <= opts.idGt) continue;
        if (!matchProps(edge.properties, opts.where)) continue;
        if (skipped < skip) {
          skipped += 1;
          continue;
        }
        out.push(edge);
        if (out.length >= limit) break;
      }
      return out;
    }
    const resp = await this.http.runQuery("tm_match_edges", {
      ns_filter: ns,
      from_label: opts.fromLabel ?? "",
      to_label: opts.toLabel ?? "",
      edge_type: opts.edgeType ?? "",
      from_id: opts.fromId ?? "",
      to_id: opts.toId ?? "",
      current_only: opts.currentOnly ?? true,
      id_gt: opts.idGt ?? "",
      skip_n: Math.max(0, skip),
      limit_n: Math.max(1, limit),
    });
    return extractList(resp, "edges")
      .map(decodeTgEdge)
      .filter((e) => matchProps(e.properties, opts.where))
      .slice(skip, skip + limit);
  }

  async countEdgesByNs(currentOnly = true): Promise<Record<string, number>> {
    this.ensureOpen();
    const resp = await this.http.runQuery("tm_count_edge_versions", {
      ns_filter: "",
      current_only: currentOnly,
    });
    const byNs = extractValue<Record<string, number>>(resp, "by_ns", {});
    return Object.fromEntries(Object.entries(byNs).map(([k, v]) => [k, Number(v)]));
  }

  async countEdgeVersionsInNs(ns: string): Promise<number> {
    this.ensureOpen();
    const resp = await this.http.runQuery("tm_count_edge_versions", {
      ns_filter: ns,
      current_only: false,
    });
    return Number(extractValue(resp, "cnt", extractValue(resp, "count", 0)));
  }

  async childNodes(
    ns: string,
    fromLabel: string,
    fromId: string,
    opts: { edgeType?: string; currentOnly?: boolean } = {},
  ): Promise<NodeRecord[]> {
    this.ensureOpen();
    const edges = await this.matchEdges(ns, {
      fromLabel,
      fromId,
      ...(opts.edgeType !== undefined ? { edgeType: opts.edgeType } : {}),
      currentOnly: opts.currentOnly ?? true,
      limit: 10_000,
    });
    const seen = new Set<string>();
    const out: NodeRecord[] = [];
    for (const e of edges) {
      const key = `${e.to_label}\x1f${e.to_id}`;
      if (seen.has(key)) continue;
      seen.add(key);
      const node = await this.getNode(ns, e.to_label, e.to_id);
      if (node) out.push(node);
    }
    return out.sort((a, b) => a.id.localeCompare(b.id));
  }

  async deleteEdgesTouchingByType(
    ns: string,
    nodeId: string,
    edgeType: string,
    label?: string,
  ): Promise<number> {
    this.ensureOpen();
    const resp = await this.http.runQuery("tm_delete_edges_touching", {
      ns_filter: ns,
      target_node_id: nodeId,
      edge_type: edgeType,
      target_label: label ?? "",
    });
    return Number(extractValue(resp, "deleted", 0));
  }

  async runCypher(
    query: string,
    params?: DocObject,
    opts?: { timeoutMs?: number; maxRows?: number },
  ): Promise<DocObject[]> {
    this.ensureOpen();
    assertReadOnlyCypher(query);
    const resp = await this.http.runCypher(query, params, opts?.timeoutMs);
    const maxRows = Math.max(0, opts?.maxRows ?? 1000);
    const results = resp.results;
    if (Array.isArray(results)) {
      return results
        .slice(0, maxRows)
        .map((r) => (r && typeof r === "object" ? (r as DocObject) : { value: r }));
    }
    if (results && typeof results === "object") {
      return [results as DocObject].slice(0, maxRows);
    }
    return [];
  }

  /**
   * Batch-sync node embeddings to TigerVector via RESTPP vertex upsert.
   *
   * Raises coded `StoreError` (`tigervector_not_configured`) if the graph schema
   * does not have the opt-in embedding attribute configured.
   */
  async upsertEmbeddings(
    ns: string,
    embeddings:
      | Record<string, readonly number[]>
      | Array<{ id: string; label?: string; embedding: readonly number[] }>
      | Array<[string, readonly number[]]>,
    opts: { label?: string; embeddingAttr?: string } = {},
  ): Promise<number> {
    this.ensureOpen();
    const attr = (opts.embeddingAttr ?? "embedding").trim();
    if (!attr) {
      throw new StoreError("embeddingAttr must be a non-empty attribute name.", {
        code: "invalid_input",
      });
    }
    const defaultLabel = opts.label ?? "Entity";
    const items: Array<[string, string, number[]]> = [];

    if (Array.isArray(embeddings)) {
      for (const entry of embeddings) {
        if (Array.isArray(entry)) {
          items.push([defaultLabel, String(entry[0]), validateVector(entry[1])]);
        } else {
          items.push([
            String(entry.label ?? defaultLabel),
            String(entry.id),
            validateVector(entry.embedding),
          ]);
        }
      }
    } else {
      for (const [nodeId, vec] of Object.entries(embeddings)) {
        items.push([defaultLabel, nodeId, validateVector(vec)]);
      }
    }
    if (items.length === 0) return 0;

    const firstItem = items[0];
    if (!firstItem) return 0;
    const expectedDim = firstItem[2].length;
    for (const [, nodeId, vec] of items) {
      if (vec.length !== expectedDim) {
        throw new StoreError(
          `Embedding dimension mismatch for '${nodeId}': expected ${expectedDim}, got ${vec.length}.`,
          { code: "invalid_input" },
        );
      }
    }

    for (let i = 0; i < items.length; i += this.batchSize) {
      const vertices: Record<string, Record<string, { value: number[] }>> = {};
      for (const [itemLabel, nodeId, vec] of items.slice(i, i + this.batchSize)) {
        const pk = nodePk(ns, itemLabel, nodeId);
        vertices[pk] = { [attr]: { value: vec } };
      }
      try {
        await this.http.upsertGraph({ vertices: { TMNode: vertices } }, true, "all");
      } catch (err) {
        if (err instanceof StoreError && isTigerVectorConfigError(err)) {
          throw new StoreError(
            `TigerVector embedding attribute '${attr}' is not configured on TMNode.`,
            {
              code: "tigervector_not_configured",
              hint: `Run ALTER GRAPH to add EMBEDDING ${attr} (DIMENSION=..., INDEX_TYPE="HNSW", METRIC="COSINE") to TMNode.`,
            },
          );
        }
        throw err;
      }
    }
    return items.length;
  }

  /**
   * Run TigerVector HNSW hybrid seeding via installed `tm_vector_search` GSQL query.
   *
   * Raises coded `StoreError` (`tigervector_not_configured`) if the query or
   * embedding attribute is not installed on the target graph.
   */
  async vectorSearch(
    ns: string,
    queryVec: readonly number[],
    opts: {
      topK?: number;
      expandDepth?: number;
      maxNeighbors?: number;
      currentOnly?: boolean;
      edgeTypes?: string[];
    } = {},
  ): Promise<VectorSearchResult[]> {
    this.ensureOpen();
    const vec = validateVector(queryVec, "queryVec");
    const params: Record<string, unknown> = {
      ns_val: ns,
      query_vec: vec,
      top_k: Math.max(1, opts.topK ?? 20),
      expand_depth: Math.max(0, opts.expandDepth ?? 1),
      max_neighbors: Math.max(0, opts.maxNeighbors ?? 100),
      current_only: opts.currentOnly ?? true,
      edge_types: opts.edgeTypes ?? [],
    };
    let resp: Record<string, unknown>;
    try {
      resp = await this.http.runQuery("tm_vector_search", params);
    } catch (err) {
      if (err instanceof StoreError && isTigerVectorConfigError(err)) {
        throw new StoreError(
          "TigerVector query 'tm_vector_search' is not configured on the target graph.",
          {
            code: "tigervector_not_configured",
            hint: "ALTER GRAPH to add the EMBEDDING attribute on TMNode and install gsql/queries/tm_vector_search.gsql.",
          },
        );
      }
      throw err;
    }
    const rawSeeds = extractList(resp, "seeds");
    return rawSeeds.map((entry) => {
      const nodeId = String(entry.node_id ?? "");
      return {
        node_id: nodeId,
        label: String(entry.label ?? ""),
        score: Number(entry.score ?? 0),
        hop: Number(entry.hop ?? 0),
        properties: decodeDoc(entry.doc, `TMNode(${nodeId})`),
      };
    });
  }
}
