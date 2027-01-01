"""Time-window graph diff calculator with entity filtering and optional timeline."""

from __future__ import annotations

import inspect
from dataclasses import dataclass, field
from datetime import datetime
from typing import Any, Mapping, Sequence

from .retrieval import _edge_from, _edge_id, _edge_to, _edge_type, _extract_node_id, parse_timestamp_ms


@dataclass(frozen=True)
class DiffEvent:
    """A single chronological change event inside a diff window."""

    timestamp: str | None
    timestamp_ms: int
    action: str  # "added", "modified", "retired"
    kind: str  # "entity", "relation", "node"
    id: str
    summary: str
    record: dict[str, Any] = field(default_factory=dict)

    def to_dict(self) -> dict[str, Any]:
        return {
            "timestamp": self.timestamp,
            "timestamp_ms": self.timestamp_ms,
            "action": self.action,
            "kind": self.kind,
            "id": self.id,
            "summary": self.summary,
            "record": self.record,
        }


@dataclass(frozen=True)
class GraphDiffResult:
    """Structured output of graph_diff()."""

    since: str | int | float | datetime
    until: str | int | float | datetime | None
    entity: str | None
    added_nodes: list[dict[str, Any]]
    modified_nodes: list[dict[str, Any]]
    added_edges: list[dict[str, Any]]
    modified_edges: list[dict[str, Any]]
    retired_edges: list[dict[str, Any]]
    timeline: list[DiffEvent] = field(default_factory=list)
    truncated: bool = False

    def to_dict(self) -> dict[str, Any]:
        return {
            "since": str(self.since),
            "until": str(self.until) if self.until is not None else None,
            "entity": self.entity,
            "added_nodes": list(self.added_nodes),
            "modified_nodes": list(self.modified_nodes),
            "added_edges": list(self.added_edges),
            "modified_edges": list(self.modified_edges),
            "retired_edges": list(self.retired_edges),
            "timeline": [ev.to_dict() for ev in self.timeline],
            "truncated": self.truncated,
        }


def _in_window(ts_ms: int | None, since_ms: int, until_ms: int | None) -> bool:
    if ts_ms is None:
        return False
    if ts_ms < since_ms:
        return False
    if until_ms is not None and ts_ms > until_ms:
        return False
    return True


def _node_created_ms(node: Mapping[str, Any]) -> tuple[str | None, int | None]:
    for key in ("created_at", "known_at", "ingested_at", "event_time"):
        raw = node.get(key)
        if raw is not None:
            return str(raw), parse_timestamp_ms(raw)
    return None, None


def _node_updated_ms(node: Mapping[str, Any]) -> tuple[str | None, int | None]:
    raw = node.get("updated_at")
    if raw is not None:
        return str(raw), parse_timestamp_ms(raw)
    return None, None


def _edge_created_ms(edge: Mapping[str, Any]) -> tuple[str | None, int | None]:
    for key in ("known_at", "ingested_at", "recorded_at", "created_at", "event_time", "valid_from"):
        raw = edge.get(key)
        if raw is not None:
            return str(raw), parse_timestamp_ms(raw)
    return None, None


def _edge_retired_ms(edge: Mapping[str, Any]) -> tuple[str | None, int | None]:
    for key in ("valid_to", "ended_at", "invalidated_at"):
        raw = edge.get(key)
        if raw is not None:
            return str(raw), parse_timestamp_ms(raw)
    return None, None


def graph_diff_from_data(
    nodes: Sequence[Mapping[str, Any]],
    edges: Sequence[Mapping[str, Any]],
    since: str | int | float | datetime,
    until: str | int | float | datetime | None = None,
    *,
    entity: str | None = None,
    timeline: bool = False,
    limit: int = 100,
) -> GraphDiffResult:
    """Calculate added, modified, and retired graph elements in [since, until]."""
    since_ms = parse_timestamp_ms(since)
    if since_ms is None:
        raise ValueError("since timestamp is required")
    until_ms = parse_timestamp_ms(until)
    if until_ms is not None and until_ms < since_ms:
        raise ValueError("until timestamp must be >= since timestamp")

    added_nodes: list[dict[str, Any]] = []
    modified_nodes: list[dict[str, Any]] = []
    added_edges: list[dict[str, Any]] = []
    modified_edges: list[dict[str, Any]] = []
    retired_edges: list[dict[str, Any]] = []
    events: list[DiffEvent] = []

    for node in sorted(nodes, key=_extract_node_id):
        nid = _extract_node_id(node)
        if entity is not None and nid != entity:
            continue
        c_raw, c_ms = _node_created_ms(node)
        u_raw, u_ms = _node_updated_ms(node)
        kind = "entity" if str(node.get("label") or node.get("type") or "").lower() != "chunk" else "node"
        name = str(node.get("name") or nid)

        if _in_window(c_ms, since_ms, until_ms):
            added_nodes.append(dict(node))
            if timeline and c_ms is not None:
                events.append(
                    DiffEvent(
                        timestamp=c_raw,
                        timestamp_ms=c_ms,
                        action="added",
                        kind=kind,
                        id=nid,
                        summary=f"added {kind} {name}",
                        record=dict(node),
                    )
                )
        elif _in_window(u_ms, since_ms, until_ms):
            modified_nodes.append(dict(node))
            if timeline and u_ms is not None:
                events.append(
                    DiffEvent(
                        timestamp=u_raw,
                        timestamp_ms=u_ms,
                        action="modified",
                        kind=kind,
                        id=nid,
                        summary=f"modified {kind} {name}",
                        record=dict(node),
                    )
                )

    for edge in sorted(edges, key=lambda e: (_edge_id(e), int(e.get("revision", 1)))):
        u = _edge_from(edge)
        v = _edge_to(edge)
        if entity is not None and u != entity and v != entity:
            continue
        eid = _edge_id(edge) or f"{u}->{v}"
        rel_type = _edge_type(edge)
        rev = int(edge.get("revision", 1))
        c_raw, c_ms = _edge_created_ms(edge)
        r_raw, r_ms = _edge_retired_ms(edge)

        if _in_window(c_ms, since_ms, until_ms):
            if rev > 1:
                modified_edges.append(dict(edge))
                action = "modified"
            else:
                added_edges.append(dict(edge))
                action = "added"
            if timeline and c_ms is not None:
                events.append(
                    DiffEvent(
                        timestamp=c_raw,
                        timestamp_ms=c_ms,
                        action=action,
                        kind="relation",
                        id=f"{eid}#{rev}",
                        summary=f"{action} relation {u} {rel_type} {v} (rev {rev})",
                        record=dict(edge),
                    )
                )

        if edge.get("is_current", True) is False or r_ms is not None:
            if _in_window(r_ms, since_ms, until_ms):
                retired_edges.append(dict(edge))
                if timeline and r_ms is not None:
                    events.append(
                        DiffEvent(
                            timestamp=r_raw,
                            timestamp_ms=r_ms,
                            action="retired",
                            kind="relation",
                            id=f"{eid}#{rev}",
                            summary=f"retired relation {u} {rel_type} {v} (rev {rev})",
                            record=dict(edge),
                        )
                    )

    max_items = max(0, limit)
    total_count = (
        len(added_nodes)
        + len(modified_nodes)
        + len(added_edges)
        + len(modified_edges)
        + len(retired_edges)
    )
    truncated = total_count > max_items

    if len(added_nodes) > max_items:
        added_nodes = added_nodes[:max_items]
    if len(modified_nodes) > max_items:
        modified_nodes = modified_nodes[:max_items]
    if len(added_edges) > max_items:
        added_edges = added_edges[:max_items]
    if len(modified_edges) > max_items:
        modified_edges = modified_edges[:max_items]
    if len(retired_edges) > max_items:
        retired_edges = retired_edges[:max_items]

    if timeline:
        events.sort(key=lambda ev: (ev.timestamp_ms, ev.action, ev.kind, ev.id))
        if len(events) > max_items:
            events = events[:max_items]
            truncated = True

    return GraphDiffResult(
        since=since,
        until=until,
        entity=entity,
        added_nodes=added_nodes,
        modified_nodes=modified_nodes,
        added_edges=added_edges,
        modified_edges=modified_edges,
        retired_edges=retired_edges,
        timeline=events if timeline else [],
        truncated=truncated,
    )


async def graph_diff(
    store: Any,
    ns: str,
    since: str | int | float | datetime,
    until: str | int | float | datetime | None = None,
    *,
    entity: str | None = None,
    timeline: bool = False,
    limit: int = 100,
) -> GraphDiffResult:
    """Async graph_diff() over any GraphStore implementing match_nodes/match_edges."""
    nodes = store.match_nodes(ns, label=None)
    if inspect.isawaitable(nodes):
        nodes = await nodes
    edges = store.match_edges(ns, current_only=False)
    if inspect.isawaitable(edges):
        edges = await edges
    return graph_diff_from_data(
        list(nodes),
        list(edges),
        since=since,
        until=until,
        entity=entity,
        timeline=timeline,
        limit=limit,
    )
