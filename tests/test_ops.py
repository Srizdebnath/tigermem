"""Tests for backend-agnostic GraphOps core operations."""

from __future__ import annotations

import asyncio
import unittest
from typing import Any

from tigermem._ops import GraphOps
from tigermem.errors import ConflictError, NotFoundError, ValidationError
from tigermem.schema import EntityTypeSpec, PropertySpec, Schema


class InMemoryGraphStore:
    """In-memory GraphPrimitives/GraphStore implementation strictly for unit tests."""

    def __init__(self) -> None:
        self._nodes: dict[tuple[str, str, str], dict[str, Any]] = {}
        self._edges: list[dict[str, Any]] = []
        self._closed = False

    async def initialize(self) -> None:
        pass

    async def close(self) -> None:
        self._closed = True

    async def get_node(self, ns: str, label: str, node_id: str) -> dict[str, Any] | None:
        node = self._nodes.get((ns, label, node_id))
        return dict(node) if node is not None else None

    async def node_exists(self, ns: str, label: str, node_id: str) -> bool:
        return (ns, label, node_id) in self._nodes

    async def upsert_node(self, ns: str, label: str, node_id: str, props: dict[str, Any]) -> None:
        self._nodes[(ns, label, node_id)] = dict(props)

    async def upsert_nodes(self, ns: str, label: str, items: list[tuple[str, dict[str, Any]]]) -> None:
        for nid, props in items:
            await self.upsert_node(ns, label, nid, props)

    async def match_nodes(
        self,
        ns: str,
        label: str,
        *,
        id_gt: str | None = None,
        skip: int = 0,
        limit: int = 1000,
    ) -> list[dict[str, Any]]:
        rows = [
            dict(props)
            for (n, lbl, nid), props in self._nodes.items()
            if n == ns and lbl == label and (id_gt is None or nid > id_gt)
        ]
        rows.sort(key=lambda r: str(r.get("id", "")))
        return rows[skip : skip + limit]

    async def count_nodes_in_ns(self, ns: str) -> int:
        return sum(1 for (n, _, _) in self._nodes if n == ns)

    async def count_nodes_by_ns(self, ns: str) -> dict[str, int]:
        counts: dict[str, int] = {}
        for n, lbl, _ in self._nodes:
            if n == ns:
                counts[lbl] = counts.get(lbl, 0) + 1
        return counts

    async def delete_node(self, ns: str, label: str, node_id: str) -> None:
        self._nodes.pop((ns, label, node_id), None)

    async def create_edge(
        self,
        ns: str,
        from_label: str,
        from_id: str,
        edge_type: str,
        to_label: str,
        to_id: str,
        edge_id: str,
        props: dict[str, Any],
        *,
        revision: int = 1,
        is_current: bool = True,
    ) -> None:
        self._edges.append(
            {
                "ns": ns,
                "from_label": from_label,
                "from_id": from_id,
                "type": edge_type,
                "to_label": to_label,
                "to_id": to_id,
                "edge_id": edge_id,
                "revision": revision,
                "is_current": is_current,
                "props": dict(props),
            }
        )

    async def get_current_edge(
        self, ns: str, from_label: str, edge_type: str, to_label: str, edge_id: str
    ) -> dict[str, Any] | None:
        for e in reversed(self._edges):
            if (
                e["ns"] == ns
                and e["from_label"] == from_label
                and e["type"] == edge_type
                and e["to_label"] == to_label
                and e["edge_id"] == edge_id
                and e["is_current"]
            ):
                return {**e, "props": dict(e["props"])}
        return None

    async def list_edge_versions(self, ns: str, edge_id: str) -> list[dict[str, Any]]:
        rows = [
            {**e, "props": dict(e["props"])}
            for e in self._edges
            if e["ns"] == ns and e["edge_id"] == edge_id
        ]
        rows.sort(key=lambda r: r["revision"])
        return rows

    async def update_current_edge(
        self,
        ns: str,
        from_label: str,
        edge_type: str,
        to_label: str,
        edge_id: str,
        props: dict[str, Any],
    ) -> None:
        for e in reversed(self._edges):
            if (
                e["ns"] == ns
                and e["from_label"] == from_label
                and e["type"] == edge_type
                and e["to_label"] == to_label
                and e["edge_id"] == edge_id
                and e["is_current"]
            ):
                e["props"] = dict(props)
                if "is_current" in props:
                    e["is_current"] = bool(props["is_current"])
                return

    async def delete_edges(
        self,
        ns: str,
        from_label: str,
        edge_type: str,
        to_label: str,
        edge_id: str,
        revisions: list[int] | None = None,
    ) -> None:
        rev_set = set(revisions) if revisions is not None else None
        self._edges = [
            e
            for e in self._edges
            if not (
                e["ns"] == ns
                and e["from_label"] == from_label
                and e["type"] == edge_type
                and e["to_label"] == to_label
                and e["edge_id"] == edge_id
                and (rev_set is None or e["revision"] in rev_set)
            )
        ]

    async def match_edges(
        self,
        ns: str,
        *,
        from_label: str | None = None,
        to_label: str | None = None,
        edge_type: str | None = None,
        from_id: str | None = None,
        to_id: str | None = None,
        current_only: bool = True,
        skip: int = 0,
        limit: int = 1000,
    ) -> list[dict[str, Any]]:
        rows = [
            {**e, "props": dict(e["props"])}
            for e in self._edges
            if e["ns"] == ns
            and (from_label is None or e["from_label"] == from_label)
            and (to_label is None or e["to_label"] == to_label)
            and (edge_type is None or e["type"] == edge_type)
            and (from_id is None or e["from_id"] == from_id)
            and (to_id is None or e["to_id"] == to_id)
            and (not current_only or e["is_current"])
        ]
        return rows[skip : skip + limit]

    async def count_edges_by_ns(self, ns: str) -> dict[str, int]:
        counts: dict[str, int] = {}
        for e in self._edges:
            if e["ns"] == ns and e["is_current"]:
                counts[e["type"]] = counts.get(e["type"], 0) + 1
        return counts

    async def count_edge_versions_in_ns(self, ns: str) -> int:
        return sum(1 for e in self._edges if e["ns"] == ns)

    async def delete_edges_touching_by_type(
        self, ns: str, label: str, node_id: str, edge_type: str
    ) -> None:
        self._edges = [
            e
            for e in self._edges
            if not (
                e["ns"] == ns
                and e["type"] == edge_type
                and (
                    (e["from_label"] == label and e["from_id"] == node_id)
                    or (e["to_label"] == label and e["to_id"] == node_id)
                )
            )
        ]

    async def run_cypher(
        self,
        query: str,
        params: dict[str, Any],
        *,
        timeout: float = 30.0,
        max_rows: int = 1000,
    ) -> list[dict[str, Any]]:
        return [{"query": query, "params": params}]


class TestGraphOps(unittest.TestCase):
    def test_entity_upsert_alias_merge_and_external_id_conflict(self) -> None:
        async def run() -> None:
            ops = GraphOps(InMemoryGraphStore())  # type: ignore[arg-type]
            schema = Schema(
                entity_types={
                    "Person": EntityTypeSpec(
                        name="Person",
                        aliases=("Human",),
                        properties={"role": PropertySpec(name="role", type="string")},
                    )
                },
                mode="strict",
            )
            r1 = await ops.upsert_entity(
                "ns", "Human", "Alice Smith",
                aliases=["Al"],
                external_ids={"github": "alice"},
                properties={"role": "eng"},
                schema=schema,
            )
            self.assertTrue(r1["created"])
            eid = r1["entity"]["id"]
            self.assertEqual(r1["entity"]["type"], "Person")

            r2 = await ops.upsert_entity(
                "ns", "Person", "Alice Smith",
                aliases=["A. Smith"],
                external_ids={"github": "alice", "slack": "U1"},
                properties={"team": "graph"},
                schema=schema,
            )
            self.assertFalse(r2["created"])
            self.assertEqual(set(r2["entity"]["aliases"]), {"Al", "A. Smith"})
            self.assertEqual(r2["entity"]["external_ids"], {"github": "alice", "slack": "U1"})
            self.assertEqual(r2["entity"]["properties"], {"role": "eng", "team": "graph"})

            with self.assertRaises(ConflictError) as ctx:
                await ops.upsert_entity(
                    "ns", "Person", "Alice Smith",
                    external_ids={"github": "different"},
                )
            self.assertEqual(ctx.exception.code, "external_id_conflict")

        asyncio.run(run())

    def test_relation_bitemporal_lifecycle_and_certification(self) -> None:
        async def run() -> None:
            ops = GraphOps(InMemoryGraphStore())  # type: ignore[arg-type]
            alice = (await ops.upsert_entity("ns", "Person", "Alice"))["entity"]["id"]
            acme = (await ops.upsert_entity("ns", "Company", "Acme"))["entity"]["id"]

            r1 = await ops.create_relation(
                "ns", alice, "works_at", acme,
                properties={"title": "SWE"},
                event_time="2024-01-01T00:00:00Z",
            )
            self.assertTrue(r1["created"])
            rid = r1["relation"]["id"]
            self.assertEqual(r1["relation"]["revision"], 1)

            # Idempotent re-write produces no new revision
            r1_dup = await ops.create_relation(
                "ns", alice, "WORKS_AT", acme,
                properties={"title": "SWE"},
                event_time="2024-01-01T00:00:00Z",
            )
            self.assertFalse(r1_dup["created"])
            self.assertEqual(r1_dup["relation"]["revision"], 1)

            # Update appends revision 2 and retires revision 1
            r2 = await ops.update_relation(
                "ns", rid, properties={"title": "Staff SWE"}, event_time="2025-01-01T00:00:00Z"
            )
            self.assertEqual(r2["revision"], 2)
            versions = await ops.list_relation_versions("ns", rid)
            self.assertEqual(len(versions), 2)
            self.assertFalse(versions[0]["is_current"])
            self.assertTrue(versions[1]["is_current"])

            # Correct fixes current revision in place
            corr = await ops.correct_relation(
                "ns", rid, properties={"level": "L6"}, reason="typo", actor="admin"
            )
            self.assertEqual(corr["revision"], 2)
            self.assertEqual(corr["properties"]["level"], "L6")
            self.assertEqual(len(corr["corrections"]), 1)

            # Certify blocks update, correct, and end
            await ops.certify_relation("ns", rid, by="vp", note="verified")
            with self.assertRaises(ConflictError) as ctx:
                await ops.update_relation("ns", rid, properties={"title": "Bad"})
            self.assertEqual(ctx.exception.code, "relation_certified")
            with self.assertRaises(ConflictError):
                await ops.end_relation("ns", rid)

            # Revoke allows ending
            await ops.certify_relation("ns", rid, revoke=True)
            ended = await ops.end_relation("ns", rid, at="2026-01-01T00:00:00Z", reason="left")
            self.assertFalse(ended["is_current"])
            self.assertEqual(ended["valid_to"], "2026-01-01T00:00:00Z")

        asyncio.run(run())

    def test_preference_versioning_and_decision_step_validation(self) -> None:
        async def run() -> None:
            ops = GraphOps(InMemoryGraphStore())  # type: ignore[arg-type]
            alice = (await ops.upsert_entity("ns", "Person", "Alice"))["entity"]["id"]
            rust = (await ops.upsert_entity("ns", "Language", "Rust"))["entity"]["id"]

            p = await ops.create_preference("ns", alice, "like", "language", rust, strength=0.7)
            p2 = await ops.update_preference("ns", p["id"], strength=0.95)
            self.assertEqual(p2["revision"], 2)
            versions = await ops.list_preference_versions("ns", p["id"])
            self.assertEqual(len(versions), 2)
            self.assertFalse(versions[0]["is_current"])

            with self.assertRaises(ValidationError):
                await ops.create_preference("ns", alice, "like", "lang", rust, strength=1.5)

            # Missing step relation fails
            with self.assertRaises(NotFoundError) as ctx:
                await ops.create_decision("ns", "Adopt Rust", steps=["relation:missing"])
            self.assertEqual(ctx.exception.code, "relation_not_found")

            rel = (await ops.create_relation("ns", alice, "USES", rust))["relation"]
            dec = await ops.create_decision(
                "ns", "Adopt Rust", actor_entity=alice, outcome_entity=rust, steps=[rel["id"]]
            )
            self.assertEqual(dec["steps"], [rel["id"]])

        asyncio.run(run())

    def test_source_versioning_diff_and_forget(self) -> None:
        async def run() -> None:
            ops = GraphOps(InMemoryGraphStore())  # type: ignore[arg-type]
            alice = (await ops.upsert_entity("ns", "Person", "Alice"))["entity"]["id"]
            acme = (await ops.upsert_entity("ns", "Company", "Acme"))["entity"]["id"]
            rel = (await ops.create_relation("ns", alice, "WORKS_AT", acme))["relation"]

            # CRLF and BOM normalize to identical source version
            sv1 = await ops.create_source_version(
                "ns", "doc-1", "\ufeffAlice works at Acme.\r\n", chunks=[{"text": "Alice works at Acme."}]
            )
            sv1_same = await ops.create_source_version("ns", "doc-1", "Alice works at Acme.\n")
            self.assertFalse(sv1["unchanged"])
            self.assertTrue(sv1_same["unchanged"])
            sv1_id = sv1["source_version"]["id"]

            sv2 = await ops.create_source_version("ns", "doc-1", "Alice left Acme and joined Beta.")
            sv2_id = sv2["source_version"]["id"]

            await ops.link_evidence("ns", alice, source_id="doc-1", source_version=sv1_id)
            await ops.link_evidence("ns", rel["id"], source_id="doc-1", source_version=sv1_id, target_label="Relation")
            await ops.link_evidence("ns", alice, source_id="doc-1", source_version=sv2_id)
            await ops.link_evidence("ns", acme, source_id="doc-1", source_version=sv2_id)

            diff = await ops.compute_source_diff("ns", sv1_id, sv2_id)
            self.assertEqual(diff["kept"], [alice])
            self.assertEqual(diff["added"], [acme])
            self.assertEqual(diff["retired"], [rel["id"]])

            # Dry run forget does not retire
            dry = await ops.forget_source("ns", "doc-1", mode="retire", dry_run=True)
            self.assertIn(rel["id"], dry["exclusive_targets"])
            self.assertTrue((await ops.get_relation("ns", rel["id"]))["is_current"])

            # Retire ends exclusive relation
            res = await ops.forget_source("ns", "doc-1", mode="retire")
            self.assertEqual(res["retired_relations"], [rel["id"]])
            self.assertFalse((await ops.get_relation("ns", rel["id"]))["is_current"])

        asyncio.run(run())

    def test_merge_and_unmerge_roundtrip(self) -> None:
        async def run() -> None:
            ops = GraphOps(InMemoryGraphStore())  # type: ignore[arg-type]
            survivor = (await ops.upsert_entity("ns", "Person", "Alice Smith", properties={"dept": "core"}))["entity"]["id"]
            absorbed = (await ops.upsert_entity("ns", "Person", "A. Smith", properties={"city": "NYC"}))["entity"]["id"]
            acme = (await ops.upsert_entity("ns", "Company", "Acme"))["entity"]["id"]
            rel = (await ops.create_relation("ns", absorbed, "WORKS_AT", acme))["relation"]

            rec = await ops.merge_entities("ns", survivor, absorbed, actor="tester", note="dup")
            self.assertIsNone(await ops.get_entity("ns", absorbed))
            merged_surv = await ops.get_entity("ns", survivor)
            self.assertIn("A. Smith", merged_surv["aliases"])
            self.assertEqual(merged_surv["properties"], {"dept": "core", "city": "NYC"})
            # Incident edge now points from survivor
            after_rel = await ops.get_relation("ns", rel["id"])
            self.assertEqual(after_rel["from_entity"], survivor)

            # Unmerge restores absorbed entity, survivor snapshot, and edge endpoint
            un = await ops.unmerge("ns", rec["id"])
            self.assertEqual(un["restored_edges"], 1)
            self.assertIsNotNone(await ops.get_entity("ns", absorbed))
            restored_rel = await ops.get_relation("ns", rel["id"])
            self.assertEqual(restored_rel["from_entity"], absorbed)

            # Double unmerge rejected
            with self.assertRaises(ConflictError):
                await ops.unmerge("ns", rec["id"])

        asyncio.run(run())


if __name__ == "__main__":
    unittest.main()
