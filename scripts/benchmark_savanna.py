#!/usr/bin/env python3
"""Benchmark TigerMem ingest throughput, retrieval latency, and contract suite.

Runs against either:
- a live TigerGraph Savanna Cloud instance configured via ``TIGERMEM_TG_HOST``,
  ``TIGERMEM_TG_GRAPH``, and ``TIGERMEM_TG_TOKEN`` / ``TIGERMEM_TG_SECRET``, or
- a local ``SQLiteStore`` when ``--sqlite`` is passed.

All reported numbers are measured directly from real store operations.
"""

from __future__ import annotations

import argparse
import asyncio
import json
import os
import random
import sys
import time
from typing import Any

from tigermem.stores.sqlite import SQLiteStore
from tigermem.stores.tigergraph import TigerGraphStore
from tigermem.testing import run_store_contract, unique_ns


def _percentile(samples: list[float], pct: float) -> float:
    if not samples:
        return 0.0
    ordered = sorted(samples)
    idx = min(len(ordered) - 1, max(0, int(round((pct / 100.0) * (len(ordered) - 1)))))
    return ordered[idx]


def _make_tg_store_from_env() -> TigerGraphStore:
    host = os.environ["TIGERMEM_TG_HOST"].strip()
    graph = os.environ.get("TIGERMEM_TG_GRAPH", "tigermem").strip() or "tigermem"
    token = os.environ.get("TIGERMEM_TG_TOKEN") or None
    secret = os.environ.get("TIGERMEM_TG_SECRET") or None
    port_raw = os.environ.get("TIGERMEM_TG_PORT", "").strip()
    port = int(port_raw) if port_raw else None
    return TigerGraphStore(host=host, graph=graph, token=token, secret=secret, port=port)


async def _run_benchmark(
    *,
    use_sqlite: bool,
    db_path: str,
    num_nodes: int,
    edges_per_node: int,
    num_queries: int,
    batch_size: int,
    seed: int,
) -> dict[str, Any]:
    rng = random.Random(seed)
    ns = unique_ns("bench")
    backend_name = f"SQLiteStore({db_path})" if use_sqlite else f"TigerGraphStore({os.environ['TIGERMEM_TG_HOST']})"

    async def _factory() -> Any:
        store = SQLiteStore(db_path) if use_sqlite else _make_tg_store_from_env()
        await store.initialize()
        return store

    store = await _factory()
    node_ids = [f"entity:node_{i:05d}" for i in range(num_nodes)]
    edge_specs: list[dict[str, Any]] = []
    edge_idx = 0
    for src in node_ids:
        for _ in range(edges_per_node):
            dst = node_ids[rng.randrange(num_nodes)]
            if dst == src and num_nodes > 1:
                dst = node_ids[(node_ids.index(src) + 1) % num_nodes]
            edge_specs.append(
                {
                    "type": "LINKS_TO",
                    "id": f"relation:bench_{edge_idx:06d}",
                    "from_label": "Entity",
                    "from_id": src,
                    "to_label": "Entity",
                    "to_id": dst,
                    "props": {"weight": round(rng.random(), 4)},
                }
            )
            edge_idx += 1

    try:
        # 1. Node ingest throughput
        t0 = time.perf_counter()
        for start in range(0, len(node_ids), batch_size):
            chunk = [
                {"label": "Entity", "id": nid, "props": {"name": nid, "idx": start + off}}
                for off, nid in enumerate(node_ids[start : start + batch_size])
            ]
            await store.upsert_nodes(ns, chunk)
        node_elapsed = time.perf_counter() - t0
        nodes_per_sec = len(node_ids) / node_elapsed if node_elapsed > 0 else 0.0

        # 2. Edge ingest throughput
        t0 = time.perf_counter()
        for start in range(0, len(edge_specs), batch_size):
            await store.create_edges(ns, edge_specs[start : start + batch_size])
        edge_elapsed = time.perf_counter() - t0
        edges_per_sec = len(edge_specs) / edge_elapsed if edge_elapsed > 0 else 0.0

        # 3. Single-hop retrieval latency
        query_seeds = [node_ids[rng.randrange(num_nodes)] for _ in range(num_queries)]
        hop1_ms: list[float] = []
        for nid in query_seeds:
            qt0 = time.perf_counter()
            await store.child_nodes(ns, "Entity", nid, edge_type="LINKS_TO")
            hop1_ms.append((time.perf_counter() - qt0) * 1000.0)

        # 4. Two-hop retrieval latency
        hop2_ms: list[float] = []
        for nid in query_seeds:
            qt0 = time.perf_counter()
            first_hop = await store.child_nodes(ns, "Entity", nid, edge_type="LINKS_TO")
            seen = {nid}
            for child in first_hop:
                cid = child["id"]
                if cid in seen:
                    continue
                seen.add(cid)
                await store.child_nodes(ns, "Entity", cid, edge_type="LINKS_TO")
            hop2_ms.append((time.perf_counter() - qt0) * 1000.0)

        # Clean up benchmark data
        for nid in node_ids:
            await store.delete_edges_touching_by_type(ns, nid, "LINKS_TO", label="Entity")
        await store.delete_nodes(ns, "Entity", node_ids)
    finally:
        await store.close()

    # 5. store_contract round-trip timing
    ct0 = time.perf_counter()
    await run_store_contract(_factory)
    contract_ms = (time.perf_counter() - ct0) * 1000.0

    return {
        "backend": backend_name,
        "namespace": ns,
        "ingest": {
            "nodes": len(node_ids),
            "node_elapsed_ms": round(node_elapsed * 1000.0, 2),
            "nodes_per_sec": round(nodes_per_sec, 1),
            "edges": len(edge_specs),
            "edge_elapsed_ms": round(edge_elapsed * 1000.0, 2),
            "edges_per_sec": round(edges_per_sec, 1),
        },
        "retrieval_single_hop_ms": {
            "queries": num_queries,
            "p50": round(_percentile(hop1_ms, 50), 3),
            "p95": round(_percentile(hop1_ms, 95), 3),
            "p99": round(_percentile(hop1_ms, 99), 3),
        },
        "retrieval_two_hop_ms": {
            "queries": num_queries,
            "p50": round(_percentile(hop2_ms, 50), 3),
            "p95": round(_percentile(hop2_ms, 95), 3),
            "p99": round(_percentile(hop2_ms, 99), 3),
        },
        "store_contract_round_trip_ms": round(contract_ms, 2),
    }


def _parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="Benchmark TigerMem against Savanna Cloud or local SQLiteStore.")
    parser.add_argument("--sqlite", action="store_true", help="Benchmark local SQLiteStore instead of Savanna Cloud.")
    parser.add_argument("--db-path", default=":memory:", help="SQLite database path when --sqlite is set.")
    parser.add_argument("--nodes", type=int, default=200, help="Number of nodes to ingest (default: 200).")
    parser.add_argument("--edges-per-node", type=int, default=2, help="Outgoing edges per node (default: 2).")
    parser.add_argument("--queries", type=int, default=50, help="Number of retrieval queries (default: 50).")
    parser.add_argument("--batch-size", type=int, default=50, help="Upsert batch size (default: 50).")
    parser.add_argument("--seed", type=int, default=42, help="Random seed for reproducible topology.")
    parser.add_argument("--json", action="store_true", help="Emit results as JSON.")
    return parser.parse_args(argv)


def main(argv: list[str] | None = None) -> int:
    args = _parse_args(argv)
    if not args.sqlite and not os.environ.get("TIGERMEM_TG_HOST", "").strip():
        print(
            "Savanna Cloud benchmark skipped: TIGERMEM_TG_HOST is not set.\n"
            "Configure TIGERMEM_TG_HOST, TIGERMEM_TG_GRAPH, and TIGERMEM_TG_TOKEN "
            "(or TIGERMEM_TG_SECRET) to benchmark a live instance,\n"
            "or pass --sqlite to benchmark the local SQLiteStore."
        )
        return 0

    if args.nodes < 1 or args.edges_per_node < 0 or args.queries < 1 or args.batch_size < 1:
        print("Error: --nodes, --queries, and --batch-size must be >= 1; --edges-per-node must be >= 0.", file=sys.stderr)
        return 2

    report = asyncio.run(
        _run_benchmark(
            use_sqlite=args.sqlite,
            db_path=args.db_path,
            num_nodes=args.nodes,
            edges_per_node=args.edges_per_node,
            num_queries=args.queries,
            batch_size=args.batch_size,
            seed=args.seed,
        )
    )

    if args.json:
        print(json.dumps(report, indent=2))
    else:
        ing = report["ingest"]
        h1 = report["retrieval_single_hop_ms"]
        h2 = report["retrieval_two_hop_ms"]
        print(f"Backend: {report['backend']}")
        print(
            f"Ingest nodes: {ing['nodes']} in {ing['node_elapsed_ms']:.2f} ms "
            f"({ing['nodes_per_sec']:.1f} nodes/sec)"
        )
        print(
            f"Ingest edges: {ing['edges']} in {ing['edge_elapsed_ms']:.2f} ms "
            f"({ing['edges_per_sec']:.1f} edges/sec)"
        )
        print(
            f"Single-hop latency ({h1['queries']} queries): "
            f"p50={h1['p50']:.3f} ms  p95={h1['p95']:.3f} ms  p99={h1['p99']:.3f} ms"
        )
        print(
            f"Two-hop latency    ({h2['queries']} queries): "
            f"p50={h2['p50']:.3f} ms  p95={h2['p95']:.3f} ms  p99={h2['p99']:.3f} ms"
        )
        print(f"store_contract round-trip: {report['store_contract_round_trip_ms']:.2f} ms")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
