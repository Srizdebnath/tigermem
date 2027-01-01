// Shared store contract suite for TypeScript GraphStore implementations.

import assert from "node:assert/strict";
import { randomUUID } from "node:crypto";
import { StoreError, ValidationError } from "./stores/docRows.js";
import type { SQLiteStore } from "./stores/sqlite.js";
import type { TigerGraphStore } from "./stores/tigergraph.js";

export type ContractStore = SQLiteStore | TigerGraphStore;

export function uniqueNs(prefix = "test"): string {
  return `${prefix}:${randomUUID().slice(0, 12)}`;
}

export async function runStoreContract(factory: () => Promise<ContractStore>): Promise<void> {
  const store = await factory();
  try {
    const ns1 = uniqueNs("ns1");
    const ns2 = uniqueNs("ns2");

    assert.equal(await store.nodeExists(ns1, "Entity", "person:ada"), false);
    assert.equal(await store.getNode(ns1, "Entity", "person:ada"), null);

    const created = await store.upsertNode(
      ns1,
      "Entity",
      "person:ada",
      { name: "Ada Lovelace", role: "engineer" },
      "VIP",
    );
    assert.equal(created.id, "person:ada");
    assert.equal(created.extra_label, "VIP");
    assert.equal(await store.nodeExists(ns1, "Entity", "person:ada"), true);

    const byExtra = await store.matchNodes(ns1, { label: "VIP" });
    assert.equal(byExtra.length, 1);
    assert.equal(await store.removeNodeLabel(ns1, "Entity", "person:ada", "VIP"), true);
    assert.equal((await store.matchNodes(ns1, { label: "VIP" })).length, 0);

    const batchCount = await store.upsertNodes(ns1, [
      { label: "Entity", id: "person:grace", props: { name: "Grace Hopper", team: "core" } },
      { label: "Entity", id: "person:linus", props: { name: "Linus Torvalds", team: "kernel" } },
      { label: "Entity", id: "org:tiger", props: { name: "TigerGraph", team: "core" } },
    ]);
    assert.equal(batchCount, 3);

    await store.upsertNode(ns2, "Entity", "person:grace", { name: "Other Grace" });
    assert.equal(await store.countNodesInNs(ns1), 4);
    assert.equal(await store.countNodesInNs(ns2), 1);

    const page1 = await store.matchNodes(ns1, { label: "Entity", limit: 2 });
    const page2 = await store.matchNodes(ns1, {
      label: "Entity",
      idGt: page1[1]?.id ?? "",
      limit: 10,
    });
    assert.equal(page1.length, 2);
    assert.equal(page2.length, 2);

    const core = await store.matchNodes(ns1, { label: "Entity", where: { team: "core" } });
    assert.deepEqual(core.map((n) => n.id).sort(), ["org:tiger", "person:grace"]);

    await store.createEdge(
      ns1,
      "WORKS_AT",
      "rel:ada",
      "Entity",
      "person:ada",
      "Entity",
      "org:tiger",
      {
        title: "Intern",
      },
      { revision: 1, isCurrent: true },
    );
    await store.createEdge(
      ns1,
      "WORKS_AT",
      "rel:ada",
      "Entity",
      "person:ada",
      "Entity",
      "org:tiger",
      {
        title: "Principal",
      },
      { revision: 2, isCurrent: true },
    );

    const cur = await store.getCurrentEdge(ns1, "rel:ada");
    assert.ok(cur);
    assert.equal(cur.revision, 2);
    assert.equal(cur.properties.title, "Principal");

    const versions = await store.listEdgeVersions(ns1, "rel:ada");
    assert.deepEqual(
      versions.map((v) => [v.revision, v.is_current]),
      [
        [1, false],
        [2, true],
      ],
    );

    const updated = await store.updateCurrentEdge(ns1, "rel:ada", { verified: true });
    assert.ok(updated);
    assert.equal(updated.properties.verified, true);

    await store.createEdges(ns1, [
      {
        type: "MENTORS",
        id: "rel:grace_linus",
        from_label: "Entity",
        from_id: "person:grace",
        to_label: "Entity",
        to_id: "person:linus",
        props: { topic: "compilers" },
      },
    ]);

    assert.equal(await store.countEdgeVersionsInNs(ns1), 3);
    assert.equal(await store.countEdgeVersionsInNs(ns2), 0);

    const children = await store.childNodes(ns1, "Entity", "person:ada", { edgeType: "WORKS_AT" });
    assert.deepEqual(
      children.map((c) => c.id),
      ["org:tiger"],
    );

    if (!store.AUTO_COMMIT) {
      await store.transaction(async () => {
        await store.upsertNode(ns1, "Entity", "person:tx_ok", { ok: true });
      });
      assert.equal(await store.nodeExists(ns1, "Entity", "person:tx_ok"), true);

      await assert.rejects(async () => {
        await store.transaction(async () => {
          await store.upsertNode(ns1, "Entity", "person:tx_fail", { ok: false });
          throw new Error("boom");
        });
      }, /boom/);
      assert.equal(await store.nodeExists(ns1, "Entity", "person:tx_fail"), false);
    }

    assert.equal(await store.deleteEdges(ns1, "rel:ada", [1]), 1);
    assert.equal(
      await store.deleteEdgesTouchingByType(ns1, "person:grace", "MENTORS", "Entity"),
      1,
    );
    assert.equal(await store.deleteNode(ns1, "Entity", "person:linus"), true);
    assert.equal(await store.deleteNode(ns1, "Entity", "person:linus"), false);
    assert.equal(await store.deleteNodes(ns1, "Entity", ["person:grace", "org:tiger"]), 2);

    await assert.rejects(
      () =>
        store.upsertNode(
          ns1,
          "Entity",
          "person:bad",
          JSON.parse('{"__proto__":{"polluted":true}}'),
        ),
      (err: unknown) => err instanceof ValidationError && err.code === "invalid_input",
    );
  } finally {
    await store.close();
    await store.close();
  }

  await assert.rejects(
    () => store.getNode("ns", "Entity", "person:ada"),
    (err: unknown) => err instanceof StoreError && err.code === "store_closed",
  );
}
