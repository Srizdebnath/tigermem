from __future__ import annotations

from tigermem.protocols import (
    STORE_METHODS,
    Embedder,
    Extractor,
    GraphPrimitives,
    GraphStore,
    LLMClient,
    Provider,
    Reranker,
    StorePlan,
)


def test_store_methods_contains_all_24_primitives_plus_lifecycle() -> None:
    expected = (
        "run_cypher",
        "get_node",
        "node_exists",
        "lock_node",
        "upsert_node",
        "upsert_nodes",
        "remove_node_label",
        "match_nodes",
        "count_nodes_in_ns",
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
        "count_edge_versions_in_ns",
        "child_nodes",
        "delete_edges_touching_by_type",
        "initialize",
        "close",
        "transaction",
    )
    assert expected == STORE_METHODS
    assert len(STORE_METHODS) == 27


def test_protocols_are_runtime_checkable() -> None:
    assert hasattr(LLMClient, "generate")
    assert hasattr(Extractor, "extract")
    assert hasattr(Embedder, "embed")
    assert hasattr(Reranker, "score")
    assert hasattr(Provider, "rerank")
    assert hasattr(GraphPrimitives, "match_edges")
    assert hasattr(GraphStore, "close")
    assert hasattr(GraphStore, "transaction")

    plan = StorePlan(relation=False, where=[], select=[("n", "id")], order_by=[], limit=10)
    assert plan.limit == 10
