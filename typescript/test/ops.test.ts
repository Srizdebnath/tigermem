import assert from "node:assert/strict";
import { describe, it } from "node:test";
import { TigerMem } from "../src/client.js";
import { ConflictError, NotFoundError, ValidationError } from "../src/errors.js";

type Rec = Record<string, unknown>;

class InMemoryGraphStore {
  private nodes = new Map<string, Rec>();
  private edges: Rec[] = [];
  private closed = false;

  private key(ns: string, label: string, id: string): string {
    return `${ns}\x1f${label}\x1f${id}`;
  }

  async initialize(): Promise<void> {}
  async close(): Promise<void> {
    this.closed = true;
  }
  async getNode(ns: string, label: string, nodeId: string): Promise<Rec | null> {
    const n = this.nodes.get(this.key(ns, label, nodeId));
    return n ? { ...n } : null;
  }
  async nodeExists(ns: string, label: string, nodeId: string): Promise<boolean> {
    return this.nodes.has(this.key(ns, label, nodeId));
  }
  async upsertNode(ns: string, label: string, nodeId: string, props: Rec): Promise<void> {
    this.nodes.set(this.key(ns, label, nodeId), { ...props });
  }
  async upsertNodes(ns: string, label: string, items: Array<[string, Rec]>): Promise<void> {
    for (const [id, p] of items) await this.upsertNode(ns, label, id, p);
  }
  async matchNodes(
    ns: string,
    opts?: { label?: string; idGt?: string; skip?: number; limit?: number },
  ): Promise<Rec[]> {
    const prefix = opts?.label ? `${ns}\x1f${opts.label}\x1f` : `${ns}\x1f`;
    const rows: Rec[] = [];
    for (const [k, v] of this.nodes.entries()) {
      if (!k.startsWith(prefix)) continue;
      const id = String(v.id ?? "");
      if (opts?.idGt && id <= opts.idGt) continue;
      rows.push({ ...v });
    }
    rows.sort((a, b) => String(a.id ?? "").localeCompare(String(b.id ?? "")));
    const skip = opts?.skip ?? 0;
    const limit = opts?.limit ?? 1000;
    return rows.slice(skip, skip + limit);
  }
  async countNodesInNs(ns: string): Promise<number> {
    let count = 0;
    for (const k of this.nodes.keys()) if (k.startsWith(`${ns}\x1f`)) count++;
    return count;
  }
  async countNodesByNs(ns: string): Promise<Record<string, number>> {
    const out: Record<string, number> = {};
    for (const k of this.nodes.keys()) {
      if (!k.startsWith(`${ns}\x1f`)) continue;
      const label = k.split("\x1f")[1] ?? "";
      out[label] = (out[label] ?? 0) + 1;
    }
    return out;
  }
  async deleteNode(ns: string, label: string, nodeId: string): Promise<void> {
    this.nodes.delete(this.key(ns, label, nodeId));
  }
  async createEdge(
    ns: string,
    edgeType: string,
    edgeId: string,
    fromLabel: string,
    fromId: string,
    toLabel: string,
    toId: string,
    props: Rec,
    opts?: { revision?: number; isCurrent?: boolean },
  ): Promise<void> {
    this.edges.push({
      ns,
      from_label: fromLabel,
      from_id: fromId,
      type: edgeType,
      to_label: toLabel,
      to_id: toId,
      edge_id: edgeId,
      revision: opts?.revision ?? 1,
      is_current: opts?.isCurrent ?? true,
      props: { ...props },
    });
  }
  async getCurrentEdge(ns: string, edgeId: string): Promise<Rec | null> {
    for (let i = this.edges.length - 1; i >= 0; i--) {
      const e = this.edges[i];
      if (e && e.ns === ns && e.edge_id === edgeId && e.is_current) {
        return { ...e, props: { ...(e.props as Rec) } };
      }
    }
    return null;
  }
  async listEdgeVersions(ns: string, edgeId: string): Promise<Rec[]> {
    return this.edges
      .filter((e) => e.ns === ns && e.edge_id === edgeId)
      .map((e) => ({ ...e, props: { ...(e.props as Rec) } }))
      .sort((a, b) => Number(a.revision) - Number(b.revision));
  }
  async updateCurrentEdge(ns: string, edgeId: string, props: Rec): Promise<void> {
    for (let i = this.edges.length - 1; i >= 0; i--) {
      const e = this.edges[i];
      if (e && e.ns === ns && e.edge_id === edgeId && e.is_current) {
        e.props = { ...props };
        if ("is_current" in props) e.is_current = Boolean(props.is_current);
        return;
      }
    }
  }
  async deleteEdges(ns: string, edgeId: string, revisions?: number[]): Promise<void> {
    const revSet = revisions ? new Set(revisions) : null;
    this.edges = this.edges.filter(
      (e) => !(e.ns === ns && e.edge_id === edgeId && (!revSet || revSet.has(Number(e.revision)))),
    );
  }
  async matchEdges(
    ns: string,
    opts?: {
      fromLabel?: string;
      toLabel?: string;
      edgeType?: string;
      fromId?: string;
      toId?: string;
      currentOnly?: boolean;
      skip?: number;
      limit?: number;
    },
  ): Promise<Rec[]> {
    const currentOnly = opts?.currentOnly ?? true;
    const rows = this.edges
      .filter(
        (e) =>
          e.ns === ns &&
          (!opts?.fromLabel || e.from_label === opts.fromLabel) &&
          (!opts?.toLabel || e.to_label === opts.toLabel) &&
          (!opts?.edgeType || e.type === opts.edgeType) &&
          (!opts?.fromId || e.from_id === opts.fromId) &&
          (!opts?.toId || e.to_id === opts.toId) &&
          (!currentOnly || e.is_current),
      )
      .map((e) => ({ ...e, props: { ...(e.props as Rec) } }));
    const skip = opts?.skip ?? 0;
    const limit = opts?.limit ?? 1000;
    return rows.slice(skip, skip + limit);
  }
  async countEdgesByNs(ns: string): Promise<Record<string, number>> {
    const out: Record<string, number> = {};
    for (const e of this.edges) {
      if (e.ns === ns && e.is_current) {
        const t = String(e.type);
        out[t] = (out[t] ?? 0) + 1;
      }
    }
    return out;
  }
  async countEdgeVersionsInNs(ns: string): Promise<number> {
    return this.edges.filter((e) => e.ns === ns).length;
  }
  async deleteEdgesTouchingByType(
    ns: string,
    label: string,
    nodeId: string,
    edgeType: string,
  ): Promise<void> {
    this.edges = this.edges.filter(
      (e) =>
        !(
          e.ns === ns &&
          e.type === edgeType &&
          ((e.from_label === label && e.from_id === nodeId) ||
            (e.to_label === label && e.to_id === nodeId))
        ),
    );
  }
  async runCypher(query: string, params: Rec): Promise<Rec[]> {
    return [{ query, params }];
  }
}

describe("GraphOps & TigerMem Client", () => {
  it("handles entity upsert, external_id conflict, and merge/unmerge", async () => {
    const g = new TigerMem(new InMemoryGraphStore() as never, { ns: "ts-test" });
    await g.initialize();
    const s = await g.entities.create("Person", "Alice Smith", {
      external_ids: { github: "alice" },
      properties: { dept: "core" },
    });
    const a = await g.entities.create("Person", "A. Smith", {
      properties: { city: "NYC" },
    });
    const acme = await g.entities.create("Company", "Acme");

    await assert.rejects(
      () => g.entities.create("Person", "Alice Smith", { external_ids: { github: "other" } }),
      (err: unknown) => err instanceof ConflictError && err.code === "external_id_conflict",
    );

    const rel = await g.relations.create(String(a.entity.id), "WORKS_AT", String(acme.entity.id));
    const mergeRec = await g.entities.merge(String(s.entity.id), String(a.entity.id), {
      actor: "test",
    });
    assert.equal(await g.entities.get(String(a.entity.id)), null);
    assert.equal((await g.relations.get(String(rel.relation.id)))?.from_entity, s.entity.id);

    const un = await g.entities.unmerge(String(mergeRec.id));
    assert.equal(un.restored_edges, 1);
    assert.equal((await g.relations.get(String(rel.relation.id)))?.from_entity, a.entity.id);
    await g.close();
  });

  it("handles bitemporal relation lifecycle, certification, and decisions", async () => {
    const g = new TigerMem(new InMemoryGraphStore() as never, { ns: "ts-rel" });
    const a = String((await g.entities.create("Person", "Alice")).entity.id);
    const b = String((await g.entities.create("Company", "Acme")).entity.id);

    const r1 = await g.relations.create(a, "works_at", b, { properties: { title: "SWE" } });
    const rid = String(r1.relation.id);
    assert.equal(r1.created, true);

    const dup = await g.relations.create(a, "WORKS_AT", b, { properties: { title: "SWE" } });
    assert.equal(dup.created, false);

    await g.relations.update(rid, { properties: { title: "Staff SWE" } });
    const versions = await g.relations.versions(rid);
    assert.equal(versions.length, 2);
    assert.equal(versions[0]?.is_current, false);
    assert.equal(versions[1]?.is_current, true);

    await g.relations.certify(rid, { by: "vp" });
    await assert.rejects(
      () => g.relations.end(rid),
      (err: unknown) => err instanceof ConflictError && err.code === "relation_certified",
    );
    await g.relations.certify(rid, { revoke: true });
    const ended = await g.relations.end(rid, { at: "2026-01-01T00:00:00Z" });
    assert.equal(ended.is_current, false);

    await assert.rejects(
      () => g.decisions.create("Bad", { steps: ["relation:missing"] }),
      (err: unknown) => err instanceof NotFoundError && err.code === "relation_not_found",
    );
    const dec = await g.decisions.create("Good", { steps: [rid] });
    assert.deepEqual(dec.steps, [rid]);
  });

  it("handles preferences, source diff, maintenance, and read-only cypher", async () => {
    const g = new TigerMem(new InMemoryGraphStore() as never, { ns: "ts-full" });
    const a = String((await g.entities.create("Person", "Alice")).entity.id);
    const l = String((await g.entities.create("Language", "TypeScript")).entity.id);

    const p = await g.preferences.create(a, "like", "language", l, { strength: 0.7 });
    const p2 = await g.preferences.update(String(p.id), { strength: 0.9 });
    assert.equal(p2.revision, 2);

    const sv1 = await g.ops.createSourceVersion("ts-full", "s1", "\ufeffHello\r\n");
    const sv1Same = await g.ops.createSourceVersion("ts-full", "s1", "Hello\n");
    assert.equal(sv1.unchanged, false);
    assert.equal(sv1Same.unchanged, true);
    const sv2 = await g.ops.createSourceVersion("ts-full", "s1", "World\n");
    await g.ops.linkEvidence("ts-full", a, {
      source_id: "s1",
      source_version: String(sv1.source_version.id),
    });
    await g.ops.linkEvidence("ts-full", a, {
      source_id: "s1",
      source_version: String(sv2.source_version.id),
    });
    await g.ops.linkEvidence("ts-full", l, {
      source_id: "s1",
      source_version: String(sv2.source_version.id),
    });
    const diff = await g.sources.diff(String(sv1.source_version.id), String(sv2.source_version.id));
    assert.deepEqual(diff, { kept: [a], added: [l], retired: [] });

    const doc = await g.maintenance.doctor();
    assert.equal(doc.ok, true);

    const rows = await g.runCypher("MATCH (n) RETURN n");
    assert.equal(rows.length, 1);
    await assert.rejects(
      () => g.runCypher("MATCH (n) DELETE n"),
      (err: unknown) => err instanceof ValidationError && err.code === "read_only_query",
    );
  });
});
