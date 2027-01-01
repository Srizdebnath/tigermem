/**
 * Time-window graph diff calculator with entity filtering and optional timeline.
 * Parity target: src/tigermem/_diff.py
 */

import {
  edgeFrom,
  edgeId,
  edgeTo,
  edgeType,
  extractNodeId,
  loadGraphFromStore,
  parseTimestampMs,
} from "./retrieval.js";
import type { GraphEdge, GraphNode, GraphStoreLike, TimestampInput } from "./retrieval.js";

function cmpStr(a: string, b: string): number {
  return a < b ? -1 : a > b ? 1 : 0;
}

export interface DiffEvent {
  timestamp: string | null;
  timestamp_ms: number;
  action: "added" | "modified" | "retired";
  kind: "entity" | "relation" | "node";
  id: string;
  summary: string;
  record: Record<string, unknown>;
}

export interface GraphDiffResult {
  since: string;
  until: string | null;
  entity: string | null;
  added_nodes: GraphNode[];
  modified_nodes: GraphNode[];
  added_edges: GraphEdge[];
  modified_edges: GraphEdge[];
  retired_edges: GraphEdge[];
  timeline: DiffEvent[];
  truncated: boolean;
}

function inWindow(tsMs: number | null, sinceMs: number, untilMs: number | null): boolean {
  if (tsMs === null) return false;
  if (tsMs < sinceMs) return false;
  if (untilMs !== null && tsMs > untilMs) return false;
  return true;
}

function nodeCreatedMs(node: GraphNode): [string | null, number | null] {
  for (const key of ["created_at", "known_at", "ingested_at", "event_time"] as const) {
    const raw = node[key];
    if (raw !== undefined && raw !== null) {
      return [String(raw), parseTimestampMs(raw)];
    }
  }
  return [null, null];
}

function nodeUpdatedMs(node: GraphNode): [string | null, number | null] {
  const raw = node.updated_at;
  if (raw !== undefined && raw !== null) {
    return [String(raw), parseTimestampMs(raw)];
  }
  return [null, null];
}

function edgeCreatedMs(edge: GraphEdge): [string | null, number | null] {
  for (const key of [
    "known_at",
    "ingested_at",
    "recorded_at",
    "created_at",
    "event_time",
    "valid_from",
  ] as const) {
    const raw = edge[key];
    if (raw !== undefined && raw !== null) {
      return [String(raw), parseTimestampMs(raw)];
    }
  }
  return [null, null];
}

function edgeRetiredMs(edge: GraphEdge): [string | null, number | null] {
  for (const key of ["valid_to", "ended_at", "invalidated_at"] as const) {
    const raw = edge[key];
    if (raw !== undefined && raw !== null) {
      return [String(raw), parseTimestampMs(raw)];
    }
  }
  return [null, null];
}

export function graphDiffFromData(
  nodes: GraphNode[],
  edges: GraphEdge[],
  since: TimestampInput,
  until: TimestampInput = null,
  opts: { entity?: string | null; timeline?: boolean; limit?: number } = {},
): GraphDiffResult {
  const sinceMs = parseTimestampMs(since);
  if (sinceMs === null) throw new Error("since timestamp is required");
  const untilMs = parseTimestampMs(until);
  if (untilMs !== null && untilMs < sinceMs) {
    throw new Error("until timestamp must be >= since timestamp");
  }
  const entity = opts.entity ?? null;
  const timeline = opts.timeline ?? false;
  const maxItems = Math.max(0, opts.limit ?? 100);

  let addedNodes: GraphNode[] = [];
  let modifiedNodes: GraphNode[] = [];
  let addedEdges: GraphEdge[] = [];
  let modifiedEdges: GraphEdge[] = [];
  let retiredEdges: GraphEdge[] = [];
  let events: DiffEvent[] = [];

  for (const node of [...nodes].sort((a, b) => cmpStr(extractNodeId(a), extractNodeId(b)))) {
    const nid = extractNodeId(node);
    if (entity !== null && nid !== entity) continue;
    const [cRaw, cMs] = nodeCreatedMs(node);
    const [uRaw, uMs] = nodeUpdatedMs(node);
    const kind =
      String(node.label ?? node.type ?? "").toLowerCase() !== "chunk" ? "entity" : "node";
    const name = String(node.name ?? nid);

    if (inWindow(cMs, sinceMs, untilMs)) {
      addedNodes.push({ ...node });
      if (timeline && cMs !== null) {
        events.push({
          timestamp: cRaw,
          timestamp_ms: cMs,
          action: "added",
          kind,
          id: nid,
          summary: `added ${kind} ${name}`,
          record: { ...node },
        });
      }
    } else if (inWindow(uMs, sinceMs, untilMs)) {
      modifiedNodes.push({ ...node });
      if (timeline && uMs !== null) {
        events.push({
          timestamp: uRaw,
          timestamp_ms: uMs,
          action: "modified",
          kind,
          id: nid,
          summary: `modified ${kind} ${name}`,
          record: { ...node },
        });
      }
    }
  }

  for (const edge of [...edges].sort((a, b) => {
    const c = cmpStr(edgeId(a), edgeId(b));
    return c !== 0 ? c : Number(a.revision ?? 1) - Number(b.revision ?? 1);
  })) {
    const u = edgeFrom(edge);
    const v = edgeTo(edge);
    if (entity !== null && u !== entity && v !== entity) continue;
    const eid = edgeId(edge) || `${u}->${v}`;
    const relType = edgeType(edge);
    const rev = Number(edge.revision ?? 1);
    const [cRaw, cMs] = edgeCreatedMs(edge);
    const [rRaw, rMs] = edgeRetiredMs(edge);

    if (inWindow(cMs, sinceMs, untilMs)) {
      const action = rev > 1 ? "modified" : "added";
      if (rev > 1) modifiedEdges.push({ ...edge });
      else addedEdges.push({ ...edge });
      if (timeline && cMs !== null) {
        events.push({
          timestamp: cRaw,
          timestamp_ms: cMs,
          action,
          kind: "relation",
          id: `${eid}#${rev}`,
          summary: `${action} relation ${u} ${relType} ${v} (rev ${rev})`,
          record: { ...edge },
        });
      }
    }

    if (edge.is_current === false || rMs !== null) {
      if (inWindow(rMs, sinceMs, untilMs)) {
        retiredEdges.push({ ...edge });
        if (timeline && rMs !== null) {
          events.push({
            timestamp: rRaw,
            timestamp_ms: rMs,
            action: "retired",
            kind: "relation",
            id: `${eid}#${rev}`,
            summary: `retired relation ${u} ${relType} ${v} (rev ${rev})`,
            record: { ...edge },
          });
        }
      }
    }
  }

  const totalCount =
    addedNodes.length +
    modifiedNodes.length +
    addedEdges.length +
    modifiedEdges.length +
    retiredEdges.length;
  let truncated = totalCount > maxItems;

  if (addedNodes.length > maxItems) addedNodes = addedNodes.slice(0, maxItems);
  if (modifiedNodes.length > maxItems) modifiedNodes = modifiedNodes.slice(0, maxItems);
  if (addedEdges.length > maxItems) addedEdges = addedEdges.slice(0, maxItems);
  if (modifiedEdges.length > maxItems) modifiedEdges = modifiedEdges.slice(0, maxItems);
  if (retiredEdges.length > maxItems) retiredEdges = retiredEdges.slice(0, maxItems);

  if (timeline) {
    events.sort((a, b) => {
      if (a.timestamp_ms !== b.timestamp_ms) return a.timestamp_ms - b.timestamp_ms;
      const c1 = cmpStr(a.action, b.action);
      if (c1 !== 0) return c1;
      const c2 = cmpStr(a.kind, b.kind);
      return c2 !== 0 ? c2 : cmpStr(a.id, b.id);
    });
    if (events.length > maxItems) {
      events = events.slice(0, maxItems);
      truncated = true;
    }
  }

  return {
    since: String(since),
    until: until !== null && until !== undefined ? String(until) : null,
    entity,
    added_nodes: addedNodes,
    modified_nodes: modifiedNodes,
    added_edges: addedEdges,
    modified_edges: modifiedEdges,
    retired_edges: retiredEdges,
    timeline: timeline ? events : [],
    truncated,
  };
}

export async function graphDiff(
  store: GraphStoreLike,
  ns: string,
  since: TimestampInput,
  until: TimestampInput = null,
  opts: { entity?: string | null; timeline?: boolean; limit?: number } = {},
): Promise<GraphDiffResult> {
  const { nodes, edges } = await loadGraphFromStore(store, ns);
  return graphDiffFromData(nodes, edges, since, until, opts);
}
