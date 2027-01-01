// Real offline SQLite GraphStore using Node's built-in `node:sqlite` (zero external deps).

import { DatabaseSync } from "node:sqlite";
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
} from "./docRows.js";

const SCHEMA_SQL = `
CREATE TABLE IF NOT EXISTS tm_nodes (
  pk TEXT PRIMARY KEY,
  ns TEXT NOT NULL,
  label TEXT NOT NULL,
  extra_label TEXT NOT NULL DEFAULT '',
  node_id TEXT NOT NULL,
  doc TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_tm_nodes_ns_label_id ON tm_nodes (ns, label, node_id);
CREATE INDEX IF NOT EXISTS idx_tm_nodes_ns_extra_id ON tm_nodes (ns, extra_label, node_id);

CREATE TABLE IF NOT EXISTS tm_edges (
  edge_key TEXT PRIMARY KEY,
  ns TEXT NOT NULL,
  edge_type TEXT NOT NULL,
  edge_id TEXT NOT NULL,
  revision INTEGER NOT NULL,
  is_current INTEGER NOT NULL,
  from_pk TEXT NOT NULL,
  to_pk TEXT NOT NULL,
  from_label TEXT NOT NULL,
  to_label TEXT NOT NULL,
  from_id TEXT NOT NULL,
  to_id TEXT NOT NULL,
  doc TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_tm_edges_ns_edge_id ON tm_edges (ns, edge_id, revision);
CREATE INDEX IF NOT EXISTS idx_tm_edges_ns_type_current ON tm_edges (ns, edge_type, is_current);
CREATE INDEX IF NOT EXISTS idx_tm_edges_ns_from ON tm_edges (ns, from_label, from_id, is_current);
CREATE INDEX IF NOT EXISTS idx_tm_edges_ns_to ON tm_edges (ns, to_label, to_id, is_current);
`;

function toNodeRecord(row: Record<string, unknown>): NodeRecord {
  const pk = String(row.pk);
  const extra = String(row.extra_label ?? "");
  return {
    pk,
    ns: String(row.ns),
    label: String(row.label),
    extra_label: extra === "" ? null : extra,
    id: String(row.node_id),
    properties: decodeDoc(row.doc, `TMNode(${pk})`),
  };
}

function toEdgeRecord(row: Record<string, unknown>): EdgeRecord {
  const ek = String(row.edge_key);
  return {
    edge_key: ek,
    ns: String(row.ns),
    type: String(row.edge_type),
    id: String(row.edge_id),
    revision: Number(row.revision),
    is_current: Number(row.is_current) === 1,
    from_label: String(row.from_label),
    from_id: String(row.from_id),
    to_label: String(row.to_label),
    to_id: String(row.to_id),
    properties: decodeDoc(row.doc, `TMEdge(${ek})`),
  };
}

export class SQLiteStore {
  readonly AUTO_COMMIT = false;
  readonly path: string;
  private readonly db: DatabaseSync;
  private closed = false;
  private txDepth = 0;

  constructor(path = ":memory:") {
    this.path = path;
    this.db = new DatabaseSync(path);
    if (path !== ":memory:") {
      this.db.exec("PRAGMA journal_mode=WAL");
    }
  }

  private ensureOpen(): void {
    if (this.closed) {
      throw new StoreError("SQLiteStore is closed.", { code: "store_closed" });
    }
  }

  async initialize(): Promise<void> {
    this.ensureOpen();
    this.db.exec(SCHEMA_SQL);
  }

  async close(): Promise<void> {
    if (this.closed) return;
    if (this.txDepth > 0) {
      try {
        this.db.exec("ROLLBACK");
      } catch {
        // ignore rollback failure during close
      }
      this.txDepth = 0;
    }
    this.closed = true;
    this.db.close();
  }

  async transaction<T>(fn: () => Promise<T>): Promise<T> {
    this.ensureOpen();
    const depth = this.txDepth;
    this.db.exec(depth === 0 ? "BEGIN IMMEDIATE" : `SAVEPOINT sp_${depth}`);
    this.txDepth = depth + 1;
    try {
      const result = await fn();
      if (!this.closed) {
        this.txDepth = Math.max(0, this.txDepth - 1);
        this.db.exec(depth === 0 ? "COMMIT" : `RELEASE SAVEPOINT sp_${depth}`);
      }
      return result;
    } catch (err) {
      if (!this.closed) {
        this.txDepth = Math.max(0, this.txDepth - 1);
        try {
          if (depth === 0) {
            this.db.exec("ROLLBACK");
          } else {
            this.db.exec(`ROLLBACK TO SAVEPOINT sp_${depth}`);
            this.db.exec(`RELEASE SAVEPOINT sp_${depth}`);
          }
        } catch {
          // ignore
        }
      }
      throw err;
    }
  }

  async getNode(ns: string, label: string, nodeId: string): Promise<NodeRecord | null> {
    this.ensureOpen();
    const pk = nodePk(ns, label, nodeId);
    const row = this.db.prepare("SELECT * FROM tm_nodes WHERE pk = ?").get(pk) as
      | Record<string, unknown>
      | undefined;
    if (row) return toNodeRecord(row);
    const byExtra = this.db
      .prepare("SELECT * FROM tm_nodes WHERE ns = ? AND extra_label = ? AND node_id = ?")
      .get(ns, label, nodeId) as Record<string, unknown> | undefined;
    return byExtra ? toNodeRecord(byExtra) : null;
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
    const encoded = encodeDoc(props, "props");
    const extra = extraLabel ?? "";
    this.db
      .prepare(
        `INSERT INTO tm_nodes (pk, ns, label, extra_label, node_id, doc)
         VALUES (?, ?, ?, ?, ?, ?)
         ON CONFLICT(pk) DO UPDATE SET
           extra_label = CASE WHEN excluded.extra_label != '' THEN excluded.extra_label ELSE tm_nodes.extra_label END,
           doc = excluded.doc`,
      )
      .run(pk, ns, label, extra, nodeId, encoded);
    const row = this.db.prepare("SELECT * FROM tm_nodes WHERE pk = ?").get(pk) as Record<
      string,
      unknown
    >;
    return toNodeRecord(row);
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
    const stmt = this.db.prepare(
      `INSERT INTO tm_nodes (pk, ns, label, extra_label, node_id, doc)
       VALUES (?, ?, ?, ?, ?, ?)
       ON CONFLICT(pk) DO UPDATE SET
         extra_label = CASE WHEN excluded.extra_label != '' THEN excluded.extra_label ELSE tm_nodes.extra_label END,
         doc = excluded.doc`,
    );
    for (const n of nodes) {
      const pk = nodePk(ns, n.label, n.id);
      stmt.run(pk, ns, n.label, n.extra_label ?? "", n.id, encodeDoc(n.props, "props"));
    }
    return nodes.length;
  }

  async removeNodeLabel(
    ns: string,
    label: string,
    nodeId: string,
    extraLabel: string,
  ): Promise<boolean> {
    this.ensureOpen();
    const pk = nodePk(ns, label, nodeId);
    const info = this.db
      .prepare("UPDATE tm_nodes SET extra_label = '' WHERE pk = ? AND extra_label = ?")
      .run(pk, extraLabel);
    return Number(info.changes) > 0;
  }

  async matchNodes(
    ns: string,
    opts: { label?: string; where?: DocObject; idGt?: string; skip?: number; limit?: number } = {},
  ): Promise<NodeRecord[]> {
    this.ensureOpen();
    const limit = opts.limit ?? 1000;
    if (limit <= 0) return [];
    const skip = opts.skip ?? 0;
    const clauses = ["ns = ?"];
    const params: Array<string | number> = [ns];
    if (opts.label) {
      clauses.push("(label = ? OR extra_label = ?)");
      params.push(opts.label, opts.label);
    }
    if (opts.idGt !== undefined) {
      clauses.push("node_id > ?");
      params.push(opts.idGt);
    }
    const rows = this.db
      .prepare(
        `SELECT * FROM tm_nodes WHERE ${clauses.join(" AND ")} ORDER BY node_id ASC, label ASC`,
      )
      .all(...params) as Array<Record<string, unknown>>;

    const out: NodeRecord[] = [];
    let skipped = 0;
    for (const row of rows) {
      const rec = toNodeRecord(row);
      if (!matchProps(rec.properties, opts.where)) continue;
      if (skipped < skip) {
        skipped += 1;
        continue;
      }
      out.push(rec);
      if (out.length >= limit) break;
    }
    return out;
  }

  async countNodesInNs(ns: string, label?: string): Promise<number> {
    this.ensureOpen();
    const row = label
      ? (this.db
          .prepare(
            "SELECT COUNT(*) AS c FROM tm_nodes WHERE ns = ? AND (label = ? OR extra_label = ?)",
          )
          .get(ns, label, label) as { c: number })
      : (this.db.prepare("SELECT COUNT(*) AS c FROM tm_nodes WHERE ns = ?").get(ns) as {
          c: number;
        });
    return Number(row?.c ?? 0);
  }

  async countNodesByNs(label?: string): Promise<Record<string, number>> {
    this.ensureOpen();
    const rows = label
      ? (this.db
          .prepare(
            "SELECT ns, COUNT(*) AS c FROM tm_nodes WHERE label = ? OR extra_label = ? GROUP BY ns",
          )
          .all(label, label) as Array<{ ns: string; c: number }>)
      : (this.db.prepare("SELECT ns, COUNT(*) AS c FROM tm_nodes GROUP BY ns").all() as Array<{
          ns: string;
          c: number;
        }>);
    const out: Record<string, number> = {};
    for (const r of rows) out[String(r.ns)] = Number(r.c);
    return out;
  }

  async deleteNode(ns: string, label: string, nodeId: string): Promise<boolean> {
    this.ensureOpen();
    const pk = nodePk(ns, label, nodeId);
    this.db
      .prepare("DELETE FROM tm_edges WHERE ns = ? AND (from_pk = ? OR to_pk = ?)")
      .run(ns, pk, pk);
    const info = this.db.prepare("DELETE FROM tm_nodes WHERE pk = ?").run(pk);
    return Number(info.changes) > 0;
  }

  async deleteNodes(ns: string, label: string, nodeIds: string[]): Promise<number> {
    this.ensureOpen();
    if (nodeIds.length === 0) return 0;
    const pks = nodeIds.map((id) => nodePk(ns, label, id));
    const ph = pks.map(() => "?").join(",");
    this.db
      .prepare(`DELETE FROM tm_edges WHERE ns = ? AND (from_pk IN (${ph}) OR to_pk IN (${ph}))`)
      .run(ns, ...pks, ...pks);
    const info = this.db.prepare(`DELETE FROM tm_nodes WHERE pk IN (${ph})`).run(...pks);
    return Number(info.changes);
  }

  async deleteNodesBy(
    ns: string,
    opts: { label?: string; where?: DocObject } = {},
  ): Promise<number> {
    this.ensureOpen();
    const nodes = await this.matchNodes(ns, {
      ...(opts.label !== undefined ? { label: opts.label } : {}),
      ...(opts.where !== undefined ? { where: opts.where } : {}),
      limit: 1_000_000,
    });
    if (nodes.length === 0) return 0;
    const pks = nodes.map((n) => n.pk);
    const ph = pks.map(() => "?").join(",");
    this.db
      .prepare(`DELETE FROM tm_edges WHERE ns = ? AND (from_pk IN (${ph}) OR to_pk IN (${ph}))`)
      .run(ns, ...pks, ...pks);
    const info = this.db.prepare(`DELETE FROM tm_nodes WHERE pk IN (${ph})`).run(...pks);
    return Number(info.changes);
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
    const ek = edgeKey(edgeId, revision);
    const fromPk = nodePk(ns, fromLabel, fromId);
    const toPk = nodePk(ns, toLabel, toId);
    const encoded = encodeDoc(props, "props");
    if (isCurrent) {
      this.db
        .prepare(
          "UPDATE tm_edges SET is_current = 0 WHERE ns = ? AND edge_id = ? AND is_current = 1",
        )
        .run(ns, edgeId);
    }
    this.db
      .prepare(
        `INSERT INTO tm_edges (
           edge_key, ns, edge_type, edge_id, revision, is_current,
           from_pk, to_pk, from_label, to_label, from_id, to_id, doc
         ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
         ON CONFLICT(edge_key) DO UPDATE SET
           edge_type = excluded.edge_type,
           is_current = excluded.is_current,
           from_pk = excluded.from_pk,
           to_pk = excluded.to_pk,
           from_label = excluded.from_label,
           to_label = excluded.to_label,
           from_id = excluded.from_id,
           to_id = excluded.to_id,
           doc = excluded.doc`,
      )
      .run(
        ek,
        ns,
        edgeType,
        edgeId,
        revision,
        isCurrent ? 1 : 0,
        fromPk,
        toPk,
        fromLabel,
        toLabel,
        fromId,
        toId,
        encoded,
      );
    const row = this.db.prepare("SELECT * FROM tm_edges WHERE edge_key = ?").get(ek) as Record<
      string,
      unknown
    >;
    return toEdgeRecord(row);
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
    for (const e of edges) {
      await this.createEdge(
        ns,
        e.type,
        e.id,
        e.from_label,
        e.from_id,
        e.to_label,
        e.to_id,
        e.props,
        {
          ...(e.revision !== undefined ? { revision: e.revision } : {}),
          ...(e.is_current !== undefined ? { isCurrent: e.is_current } : {}),
        },
      );
    }
    return edges.length;
  }

  async getCurrentEdge(ns: string, edgeId: string): Promise<EdgeRecord | null> {
    this.ensureOpen();
    const row = this.db
      .prepare(
        "SELECT * FROM tm_edges WHERE ns = ? AND edge_id = ? AND is_current = 1 ORDER BY revision DESC LIMIT 1",
      )
      .get(ns, edgeId) as Record<string, unknown> | undefined;
    return row ? toEdgeRecord(row) : null;
  }

  async listEdgeVersions(ns: string, edgeId: string): Promise<EdgeRecord[]> {
    this.ensureOpen();
    const rows = this.db
      .prepare("SELECT * FROM tm_edges WHERE ns = ? AND edge_id = ? ORDER BY revision ASC")
      .all(ns, edgeId) as Array<Record<string, unknown>>;
    return rows.map(toEdgeRecord);
  }

  async updateCurrentEdge(
    ns: string,
    edgeId: string,
    props: DocObject,
    isCurrent?: boolean,
  ): Promise<EdgeRecord | null> {
    this.ensureOpen();
    const row = this.db
      .prepare(
        "SELECT * FROM tm_edges WHERE ns = ? AND edge_id = ? AND is_current = 1 ORDER BY revision DESC LIMIT 1",
      )
      .get(ns, edgeId) as Record<string, unknown> | undefined;
    if (!row) return null;
    const merged = { ...decodeDoc(row.doc, `TMEdge(${String(row.edge_key)})`), ...props };
    const encoded = encodeDoc(merged, "props");
    const newCur = isCurrent === undefined ? Number(row.is_current) : isCurrent ? 1 : 0;
    this.db
      .prepare("UPDATE tm_edges SET doc = ?, is_current = ? WHERE edge_key = ?")
      .run(encoded, newCur, String(row.edge_key));
    const updated = this.db
      .prepare("SELECT * FROM tm_edges WHERE edge_key = ?")
      .get(String(row.edge_key)) as Record<string, unknown>;
    return toEdgeRecord(updated);
  }

  async deleteEdges(ns: string, edgeId: string, revisions?: number[]): Promise<number> {
    this.ensureOpen();
    if (!revisions) {
      const info = this.db
        .prepare("DELETE FROM tm_edges WHERE ns = ? AND edge_id = ?")
        .run(ns, edgeId);
      return Number(info.changes);
    }
    if (revisions.length === 0) return 0;
    const ph = revisions.map(() => "?").join(",");
    const info = this.db
      .prepare(`DELETE FROM tm_edges WHERE ns = ? AND edge_id = ? AND revision IN (${ph})`)
      .run(ns, edgeId, ...revisions);
    return Number(info.changes);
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
    const clauses = ["ns = ?"];
    const params: Array<string | number> = [ns];
    if (opts.fromLabel) {
      clauses.push("from_label = ?");
      params.push(opts.fromLabel);
    }
    if (opts.toLabel) {
      clauses.push("to_label = ?");
      params.push(opts.toLabel);
    }
    if (opts.edgeType) {
      clauses.push("edge_type = ?");
      params.push(opts.edgeType);
    }
    if (opts.fromId) {
      clauses.push("from_id = ?");
      params.push(opts.fromId);
    }
    if (opts.toId) {
      clauses.push("to_id = ?");
      params.push(opts.toId);
    }
    if (opts.currentOnly ?? true) {
      clauses.push("is_current = 1");
    }
    if (opts.idGt !== undefined) {
      clauses.push("edge_id > ?");
      params.push(opts.idGt);
    }
    const rows = this.db
      .prepare(
        `SELECT * FROM tm_edges WHERE ${clauses.join(" AND ")} ORDER BY edge_id ASC, revision ASC`,
      )
      .all(...params) as Array<Record<string, unknown>>;

    const out: EdgeRecord[] = [];
    let skipped = 0;
    for (const row of rows) {
      const rec = toEdgeRecord(row);
      if (!matchProps(rec.properties, opts.where)) continue;
      if (skipped < skip) {
        skipped += 1;
        continue;
      }
      out.push(rec);
      if (out.length >= limit) break;
    }
    return out;
  }

  async countEdgesByNs(currentOnly = true): Promise<Record<string, number>> {
    this.ensureOpen();
    const rows = currentOnly
      ? (this.db
          .prepare("SELECT ns, COUNT(*) AS c FROM tm_edges WHERE is_current = 1 GROUP BY ns")
          .all() as Array<{
          ns: string;
          c: number;
        }>)
      : (this.db.prepare("SELECT ns, COUNT(*) AS c FROM tm_edges GROUP BY ns").all() as Array<{
          ns: string;
          c: number;
        }>);
    const out: Record<string, number> = {};
    for (const r of rows) out[String(r.ns)] = Number(r.c);
    return out;
  }

  async countEdgeVersionsInNs(ns: string): Promise<number> {
    this.ensureOpen();
    const row = this.db.prepare("SELECT COUNT(*) AS c FROM tm_edges WHERE ns = ?").get(ns) as {
      c: number;
    };
    return Number(row?.c ?? 0);
  }

  async childNodes(
    ns: string,
    fromLabel: string,
    fromId: string,
    opts: { edgeType?: string; currentOnly?: boolean } = {},
  ): Promise<NodeRecord[]> {
    this.ensureOpen();
    const clauses = ["e.ns = ?", "e.from_label = ?", "e.from_id = ?"];
    const params: Array<string | number> = [ns, fromLabel, fromId];
    if (opts.edgeType) {
      clauses.push("e.edge_type = ?");
      params.push(opts.edgeType);
    }
    if (opts.currentOnly ?? true) {
      clauses.push("e.is_current = 1");
    }
    const rows = this.db
      .prepare(
        `SELECT DISTINCT n.*
         FROM tm_edges e
         JOIN tm_nodes n ON n.pk = e.to_pk
         WHERE ${clauses.join(" AND ")}
         ORDER BY n.node_id ASC`,
      )
      .all(...params) as Array<Record<string, unknown>>;
    return rows.map(toNodeRecord);
  }

  async deleteEdgesTouchingByType(
    ns: string,
    nodeId: string,
    edgeType: string,
    label?: string,
  ): Promise<number> {
    this.ensureOpen();
    const info = label
      ? (() => {
          const pk = nodePk(ns, label, nodeId);
          return this.db
            .prepare(
              "DELETE FROM tm_edges WHERE ns = ? AND edge_type = ? AND (from_pk = ? OR to_pk = ?)",
            )
            .run(ns, edgeType, pk, pk);
        })()
      : this.db
          .prepare(
            "DELETE FROM tm_edges WHERE ns = ? AND edge_type = ? AND (from_id = ? OR to_id = ?)",
          )
          .run(ns, edgeType, nodeId, nodeId);
    return Number(info.changes);
  }

  async runCypher(
    query: string,
    _params?: DocObject,
    _opts?: { timeoutMs?: number; maxRows?: number },
  ): Promise<DocObject[]> {
    this.ensureOpen();
    assertReadOnlyCypher(query);
    throw new StoreError("SQLiteStore does not execute openCypher queries; use TigerGraphStore.", {
      code: "unsupported_operation",
    });
  }
}
