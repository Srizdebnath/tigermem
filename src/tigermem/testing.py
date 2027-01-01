"""Shared store contract test suite for any TigerMem GraphStore backend."""

from __future__ import annotations

import uuid
from collections.abc import Awaitable, Callable
from typing import Any

from tigermem.stores._docrows import StoreError, ValidationError

StoreFactory = Callable[[], Awaitable[Any]]


def unique_ns(prefix: str = "test") -> str:
    """Return a globally unique namespace string for isolated test runs."""
    return f"{prefix}:{uuid.uuid4().hex[:12]}"


async def run_store_contract(factory: StoreFactory) -> None:
    """Run the full TigerMem GraphStore contract suite against a backend."""
    store = await factory()
    try:
        ns1 = unique_ns("ns1")
        ns2 = unique_ns("ns2")

        # 1. Node upsert / get / exists / extra_label
        assert await store.node_exists(ns1, "Entity", "person:ada") is False
        assert await store.get_node(ns1, "Entity", "person:ada") is None

        created = await store.upsert_node(
            ns1,
            "Entity",
            "person:ada",
            {"name": "Ada Lovelace", "role": "engineer"},
            extra_label="VIP",
        )
        assert created["id"] == "person:ada"
        assert created["properties"]["name"] == "Ada Lovelace"
        assert created["extra_label"] == "VIP"
        assert await store.node_exists(ns1, "Entity", "person:ada") is True

        fetched = await store.get_node(ns1, "Entity", "person:ada")
        assert fetched is not None
        assert fetched["properties"]["role"] == "engineer"

        # Lookup by extra_label
        by_extra = await store.match_nodes(ns1, label="VIP")
        assert len(by_extra) == 1
        assert by_extra[0]["id"] == "person:ada"

        # Remove extra_label
        removed = await store.remove_node_label(ns1, "Entity", "person:ada", "VIP")
        assert removed is True
        assert await store.match_nodes(ns1, label="VIP") == []

        # 2. Batch upsert_nodes + pagination + where filter + namespace isolation
        batch_count = await store.upsert_nodes(
            ns1,
            [
                {"label": "Entity", "id": "person:grace", "props": {"name": "Grace Hopper", "team": "core"}},
                {"label": "Entity", "id": "person:linus", "props": {"name": "Linus Torvalds", "team": "kernel"}},
                {"label": "Entity", "id": "org:tiger", "props": {"name": "TigerGraph", "team": "core"}},
            ],
        )
        assert batch_count == 3

        await store.upsert_node(ns2, "Entity", "person:grace", {"name": "Other Grace"})

        assert await store.count_nodes_in_ns(ns1) == 4
        assert await store.count_nodes_in_ns(ns2) == 1
        counts_by_ns = await store.count_nodes_by_ns()
        assert counts_by_ns[ns1] == 4
        assert counts_by_ns[ns2] == 1

        page1 = await store.match_nodes(ns1, label="Entity", limit=2)
        assert len(page1) == 2
        page2 = await store.match_nodes(ns1, label="Entity", id_gt=page1[-1]["id"], limit=10)
        assert len(page2) == 2
        assert {n["id"] for n in page1}.isdisjoint({n["id"] for n in page2})

        core_nodes = await store.match_nodes(ns1, label="Entity", where={"team": "core"})
        assert {n["id"] for n in core_nodes} == {"org:tiger", "person:grace"}

        # 3. Edges: versioned creation, current vs history, update, match, child_nodes
        e1 = await store.create_edge(
            ns1,
            "WORKS_AT",
            "relation:ada_works_at",
            "Entity",
            "person:ada",
            "Entity",
            "org:tiger",
            {"title": "Intern"},
            revision=1,
            is_current=True,
        )
        assert e1["revision"] == 1
        assert e1["is_current"] is True

        e2 = await store.create_edge(
            ns1,
            "WORKS_AT",
            "relation:ada_works_at",
            "Entity",
            "person:ada",
            "Entity",
            "org:tiger",
            {"title": "Principal Engineer"},
            revision=2,
            is_current=True,
        )
        assert e2["revision"] == 2

        current = await store.get_current_edge(ns1, "relation:ada_works_at")
        assert current is not None
        assert current["revision"] == 2
        assert current["properties"]["title"] == "Principal Engineer"

        versions = await store.list_edge_versions(ns1, "relation:ada_works_at")
        assert [v["revision"] for v in versions] == [1, 2]
        assert versions[0]["is_current"] is False
        assert versions[1]["is_current"] is True

        updated = await store.update_current_edge(
            ns1,
            "relation:ada_works_at",
            {"verified": True},
        )
        assert updated is not None
        assert updated["properties"]["title"] == "Principal Engineer"
        assert updated["properties"]["verified"] is True

        await store.create_edges(
            ns1,
            [
                {
                    "type": "MENTORS",
                    "id": "relation:grace_mentors_linus",
                    "from_label": "Entity",
                    "from_id": "person:grace",
                    "to_label": "Entity",
                    "to_id": "person:linus",
                    "props": {"topic": "compilers"},
                },
                {
                    "type": "WORKS_AT",
                    "id": "relation:grace_works_at",
                    "from_label": "Entity",
                    "from_id": "person:grace",
                    "to_label": "Entity",
                    "to_id": "org:tiger",
                    "props": {"title": "Advisor"},
                },
            ],
        )

        # Edge counts & namespace isolation
        assert await store.count_edge_versions_in_ns(ns1) == 4
        assert await store.count_edge_versions_in_ns(ns2) == 0
        edges_cur_by_ns = await store.count_edges_by_ns(current_only=True)
        assert edges_cur_by_ns[ns1] == 3

        # match_edges filtering
        works_at = await store.match_edges(ns1, edge_type="WORKS_AT", current_only=True)
        assert len(works_at) == 2
        all_versions = await store.match_edges(ns1, edge_type="WORKS_AT", current_only=False)
        assert len(all_versions) == 3

        # child_nodes
        children = await store.child_nodes(ns1, "Entity", "person:ada", edge_type="WORKS_AT")
        assert [c["id"] for c in children] == ["org:tiger"]

        # 4. lock_node works as async context manager
        async with store.lock_node(ns1, "Entity", "person:ada"):
            pass

        # 5. Transactions: commit and rollback (for non-AUTO_COMMIT stores)
        if not getattr(store, "AUTO_COMMIT", False):
            async with store.transaction():
                await store.upsert_node(ns1, "Entity", "person:tx_ok", {"ok": True})
            assert await store.node_exists(ns1, "Entity", "person:tx_ok") is True

            try:
                async with store.transaction():
                    await store.upsert_node(ns1, "Entity", "person:tx_fail", {"ok": False})
                    raise RuntimeError("boom")
            except RuntimeError:
                pass
            assert await store.node_exists(ns1, "Entity", "person:tx_fail") is False

        # 6. Deletions
        deleted_edges = await store.delete_edges(ns1, "relation:ada_works_at", revisions=[1])
        assert deleted_edges == 1
        assert len(await store.list_edge_versions(ns1, "relation:ada_works_at")) == 1

        deleted_touching = await store.delete_edges_touching_by_type(ns1, "person:grace", "MENTORS", label="Entity")
        assert deleted_touching == 1

        deleted_by = await store.delete_nodes_by(ns1, "Entity", where={"ok": True})
        assert deleted_by in (0, 1)

        assert await store.delete_node(ns1, "Entity", "person:linus") is True
        assert await store.delete_node(ns1, "Entity", "person:linus") is False
        assert await store.delete_nodes(ns1, "Entity", ["person:grace", "org:tiger"]) == 2

        # Validation: forbidden __proto__ key rejected
        try:
            await store.upsert_node(ns1, "Entity", "person:bad", {"__proto__": {"polluted": True}})
        except ValidationError as exc:
            assert exc.code == "invalid_input"
        else:
            raise AssertionError("Expected ValidationError for __proto__ key")
    finally:
        await store.close()
        # Second close must be an idempotent no-op.
        await store.close()

    # Post-close operations must raise StoreError(code="store_closed").
    try:
        await store.get_node("ns", "Entity", "person:ada")
    except StoreError as exc:
        assert exc.code == "store_closed"
    else:
        raise AssertionError("Expected StoreError(code='store_closed') after close()")
