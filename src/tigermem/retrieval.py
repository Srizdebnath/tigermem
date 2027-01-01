"""Deterministic retrieval, traversal, bitemporal filtering, reranking, and packing."""

from __future__ import annotations

import inspect
import math
import re
import unicodedata
from collections import deque
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field
from datetime import datetime, timezone
from typing import Any

from .errors import ValidationError

DEFAULT_SKIP_HUBS = 50
DEFAULT_BM25_K1 = 1.5
DEFAULT_BM25_B = 0.75
DEFAULT_PPR_DAMPING = 0.85
DEFAULT_PPR_ITERATIONS = 20

VALID_SEEDS = ("bm25", "synonyms", "embeddings", "tigervector")
VALID_TRAVERSALS = ("bfs", "dfs", "ppr")
VALID_RERANKS = ("off", "lexical", "embeddings")
VALID_VALID_MODES = ("overlaps", "starts")
VALID_DIRECTIONS = ("both", "out", "in")


def _normalize_text(text: str) -> str:
    return unicodedata.normalize("NFC", text)


def _round6(value: float) -> float:
    rounded = round(float(value), 6)
    return 0.0 if rounded == 0.0 else rounded


def tokenize(text: str) -> list[str]:
    """Deterministic ASCII alphanumeric lowercase tokenization."""
    if not text:
        return []
    return re.findall(r"[a-z0-9]+", text.lower())


def estimate_tokens(text: str) -> int:
    """Deterministic token estimate matching the TypeScript implementation."""
    if not text:
        return 0
    return max(1, (len(text) + 3) // 4)


def parse_timestamp_ms(value: str | int | float | datetime | None) -> int | None:
    """Parse an ISO-8601 string, datetime, or epoch seconds/ms into UTC epoch milliseconds."""
    if value is None:
        return None
    if isinstance(value, bool):
        raise ValueError(f"Invalid timestamp: {value!r}")
    if isinstance(value, datetime):
        dt = value if value.tzinfo is not None else value.replace(tzinfo=timezone.utc)
        return int(dt.timestamp() * 1000)
    if isinstance(value, (int, float)):
        if math.isnan(value) or math.isinf(value):
            raise ValueError(f"Invalid timestamp: {value!r}")
        # Heuristic: values >= 1e12 are already milliseconds.
        return int(value) if abs(value) >= 1_000_000_000_000 else int(value * 1000)
    if isinstance(value, str):
        raw = value.strip()
        if not raw:
            return None
        if raw.endswith("Z"):
            raw = raw[:-1] + "+00:00"
        dt = datetime.fromisoformat(raw)
        if dt.tzinfo is None:
            dt = dt.replace(tzinfo=timezone.utc)
        return int(dt.timestamp() * 1000)
    raise ValueError(f"Unsupported timestamp type: {type(value).__name__}")


def _cosine_similarity(a: Sequence[float], b: Sequence[float]) -> float:
    if len(a) != len(b) or not a:
        return 0.0
    dot = 0.0
    norm_a = 0.0
    norm_b = 0.0
    for x, y in zip(a, b, strict=True):
        dot += x * y
        norm_a += x * x
        norm_b += y * y
    denom = math.sqrt(norm_a) * math.sqrt(norm_b)
    if denom == 0.0:
        return 0.0
    return dot / denom


def _jaccard_tokens(a: Sequence[str], b: Sequence[str]) -> float:
    set_a = set(a)
    set_b = set(b)
    if not set_a or not set_b:
        return 0.0
    return len(set_a & set_b) / len(set_a | set_b)


def bm25_scores(
    query_tokens: Sequence[str],
    docs_tokens: Sequence[Sequence[str]],
    *,
    k1: float = DEFAULT_BM25_K1,
    b: float = DEFAULT_BM25_B,
) -> list[float]:
    """Compute Okapi BM25 scores for each document against query tokens."""
    n_docs = len(docs_tokens)
    if n_docs == 0 or not query_tokens:
        return [0.0] * n_docs

    avgdl = sum(len(d) for d in docs_tokens) / n_docs
    if avgdl == 0.0:
        return [0.0] * n_docs

    df: dict[str, int] = {}
    unique_query = sorted(set(query_tokens))
    doc_tfs: list[dict[str, int]] = []
    for tokens in docs_tokens:
        tf: dict[str, int] = {}
        for tok in tokens:
            tf[tok] = tf.get(tok, 0) + 1
        doc_tfs.append(tf)
        for tok in unique_query:
            if tok in tf:
                df[tok] = df.get(tok, 0) + 1

    scores: list[float] = []
    for i, tf in enumerate(doc_tfs):
        dl = len(docs_tokens[i])
        score = 0.0
        for tok in unique_query:
            freq = tf.get(tok, 0)
            if freq == 0:
                continue
            doc_freq = df.get(tok, 0)
            idf = math.log((n_docs - doc_freq + 0.5) / (doc_freq + 0.5) + 1.0)
            denom = freq + k1 * (1.0 - b + b * (dl / avgdl))
            score += idf * ((freq * (k1 + 1.0)) / denom)
        scores.append(score)
    return scores


def expand_query_synonyms(
    query_tokens: Sequence[str],
    synonyms: Mapping[str, Sequence[str]] | None,
) -> list[str]:
    """Expand query tokens using query-time schema synonyms without mutating IDs."""
    expanded: list[str] = list(query_tokens)
    if not synonyms:
        return expanded

    # Build lowercase lookup map.
    norm_map: dict[str, list[str]] = {}
    for key, values in synonyms.items():
        key_tokens = tokenize(key)
        all_terms = [key, *values]
        for term in all_terms:
            for tok in tokenize(term):
                norm_map.setdefault(tok, [])
                for t in key_tokens:
                    if t not in norm_map[tok]:
                        norm_map[tok].append(t)
                for v in values:
                    for vt in tokenize(v):
                        if vt not in norm_map[tok]:
                            norm_map[tok].append(vt)

    seen = set(expanded)
    for tok in list(query_tokens):
        for syn in norm_map.get(tok, ()):
            if syn not in seen:
                seen.add(syn)
                expanded.append(syn)
    return expanded


def _extract_node_id(node: Mapping[str, Any]) -> str:
    return str(node.get("id") or node.get("node_id") or "")


def _extract_node_type(node: Mapping[str, Any]) -> str:
    return str(node.get("type") or node.get("label") or "Entity")


def _extract_node_text(node: Mapping[str, Any]) -> str:
    parts: list[str] = []
    for key in ("name", "title", "text", "summary", "quote", "content", "rationale"):
        val = node.get(key)
        if isinstance(val, str) and val.strip():
            parts.append(val.strip())
    aliases = node.get("aliases")
    if isinstance(aliases, (list, tuple)):
        parts.extend(str(a) for a in aliases if a)
    props = node.get("properties")
    if isinstance(props, Mapping):
        for k in sorted(props.keys()):
            v = props[k]
            if isinstance(v, (str, int, float, bool)):
                parts.append(f"{k} {v}")
    return _normalize_text(" ".join(parts))


def _is_passage_node(node: Mapping[str, Any]) -> bool:
    label = str(node.get("label") or node.get("type") or "").lower()
    if label in ("chunk", "sourceversion", "passage", "source_passage"):
        return True
    if "text" in node and "chunk_id" in node:
        return True
    return ":chunk:" in _extract_node_id(node)


def _edge_id(edge: Mapping[str, Any]) -> str:
    return str(edge.get("id") or edge.get("edge_id") or "")


def _edge_from(edge: Mapping[str, Any]) -> str:
    return str(edge.get("from_entity") or edge.get("from_id") or edge.get("from") or "")


def _edge_to(edge: Mapping[str, Any]) -> str:
    return str(edge.get("to_entity") or edge.get("to_id") or edge.get("to") or "")


def _edge_type(edge: Mapping[str, Any]) -> str:
    return str(edge.get("type") or edge.get("edge_type") or "")


def _edge_source_ids(edge: Mapping[str, Any]) -> set[str]:
    out: set[str] = set()
    sid = edge.get("source_id")
    if isinstance(sid, str) and sid:
        out.add(sid)
    evidence = edge.get("evidence")
    if isinstance(evidence, (list, tuple)):
        for ev in evidence:
            if isinstance(ev, Mapping):
                ev_sid = ev.get("source_id")
                if isinstance(ev_sid, str) and ev_sid:
                    out.add(ev_sid)
    return out


def _edge_text(edge: Mapping[str, Any], node_map: Mapping[str, Mapping[str, Any]]) -> str:
    from_id = _edge_from(edge)
    to_id = _edge_to(edge)
    from_name = str(node_map.get(from_id, {}).get("name") or from_id)
    to_name = str(node_map.get(to_id, {}).get("name") or to_id)
    rel_type = _edge_type(edge)
    parts = [from_name, rel_type, to_name]
    props = edge.get("properties")
    if isinstance(props, Mapping):
        for k in sorted(props.keys()):
            v = props[k]
            if isinstance(v, (str, int, float, bool)):
                parts.append(f"{k}={v}")
    return _normalize_text(" ".join(parts))


def _edge_valid_from_ms(edge: Mapping[str, Any]) -> int | None:
    for key in ("valid_from", "event_time", "created_at"):
        if edge.get(key) is not None:
            return parse_timestamp_ms(edge[key])
    return None


def _edge_valid_to_ms(edge: Mapping[str, Any]) -> int | None:
    for key in ("valid_to", "ended_at"):
        if edge.get(key) is not None:
            return parse_timestamp_ms(edge[key])
    return None


def _edge_known_at_ms(edge: Mapping[str, Any]) -> int | None:
    for key in ("known_at", "ingested_at", "recorded_at", "created_at"):
        if edge.get(key) is not None:
            return parse_timestamp_ms(edge[key])
    return None


def is_edge_visible(
    edge: Mapping[str, Any],
    *,
    as_of_ms: int | None = None,
    known_at_ms: int | None = None,
    valid_from_ms: int | None = None,
    valid_to_ms: int | None = None,
    valid_mode: str = "overlaps",
    include_invalidated: bool = False,
    relation_types: Sequence[str] | None = None,
    source_ids: Sequence[str] | None = None,
) -> bool:
    """Evaluate bitemporal visibility and type/source filters on a single edge."""
    if valid_mode not in VALID_VALID_MODES:
        raise ValueError(f"Invalid valid_mode {valid_mode!r}; expected one of {VALID_VALID_MODES}")

    if relation_types:
        allowed_rel = {r.upper() for r in relation_types}
        if _edge_type(edge).upper() not in allowed_rel:
            return False

    if source_ids:
        allowed_src = set(source_ids)
        if not (_edge_source_ids(edge) & allowed_src):
            return False

    # System/ingestion time cutoff: edge must have been known at or before known_at_ms.
    if known_at_ms is not None:
        ek = _edge_known_at_ms(edge)
        if ek is not None and ek > known_at_ms:
            return False

    # Current-only filter applies when not doing a historical as_of/known_at query.
    is_historical = as_of_ms is not None or known_at_ms is not None
    is_current = edge.get("is_current", True)
    if not include_invalidated and not is_historical and is_current is False:
        return False

    ev_start = _edge_valid_from_ms(edge)
    ev_end = _edge_valid_to_ms(edge)

    # Valid-time point query (as_of): valid_from <= as_of < valid_to.
    if as_of_ms is not None:
        if ev_start is not None and ev_start > as_of_ms:
            return False
        if ev_end is not None and as_of_ms >= ev_end:
            return False
        # If no explicit valid_to is set on an invalidated edge and we aren't including invalidated,
        # keep it hidden only when valid_from/valid_to don't establish historical validity.
        if ev_end is None and is_current is False and not include_invalidated and known_at_ms is None:
            return False

    # Valid-time window query (valid_from / valid_to).
    if valid_from_ms is not None or valid_to_ms is not None:
        if valid_mode == "starts":
            if ev_start is None:
                return False
            if valid_from_ms is not None and ev_start < valid_from_ms:
                return False
            if valid_to_ms is not None and ev_start >= valid_to_ms:
                return False
        else:  # overlaps
            if valid_to_ms is not None and ev_start is not None and ev_start >= valid_to_ms:
                return False
            if valid_from_ms is not None and ev_end is not None and ev_end <= valid_from_ms:
                return False

    return True


def _dedupe_current_edges(
    edges: Sequence[Mapping[str, Any]],
    *,
    as_of_ms: int | None,
    known_at_ms: int | None,
) -> list[Mapping[str, Any]]:
    """For historical queries, pick the latest revision per edge_id visible at the cutoff."""
    if as_of_ms is None and known_at_ms is None:
        return list(edges)

    by_id: dict[str, Mapping[str, Any]] = {}
    no_id: list[Mapping[str, Any]] = []
    for edge in edges:
        eid = _edge_id(edge)
        if not eid:
            no_id.append(edge)
            continue
        prev = by_id.get(eid)
        if prev is None or int(edge.get("revision", 0)) >= int(prev.get("revision", 0)):
            by_id[eid] = edge
    return [*sorted(by_id.values(), key=lambda e: (_edge_id(e), int(e.get("revision", 0)))), *no_id]


@dataclass(frozen=True)
class ScoreParts:
    """Detailed score breakdown returned when explain=True."""

    seed_score: float
    traversal_score: float
    rerank_score: float
    recency_factor: float
    diversity_penalty: float
    total_score: float
    seed_method: str
    hop_distance: int
    hub_skipped: bool = False

    def to_dict(self) -> dict[str, Any]:
        return {
            "seed_score": _round6(self.seed_score),
            "traversal_score": _round6(self.traversal_score),
            "rerank_score": _round6(self.rerank_score),
            "recency_factor": _round6(self.recency_factor),
            "diversity_penalty": _round6(self.diversity_penalty),
            "total_score": _round6(self.total_score),
            "seed_method": self.seed_method,
            "hop_distance": self.hop_distance,
            "hub_skipped": self.hub_skipped,
        }


@dataclass(frozen=True)
class RetrievalItem:
    """A single formatted passage or graph fact in a retrieval result."""

    kind: str  # "source" or "graph"
    id: str
    text: str
    score: float
    tokens: int
    metadata: dict[str, Any] = field(default_factory=dict)
    score_parts: ScoreParts | None = None

    def to_dict(self) -> dict[str, Any]:
        data: dict[str, Any] = {
            "kind": self.kind,
            "id": self.id,
            "text": self.text,
            "score": _round6(self.score),
            "tokens": self.tokens,
            "metadata": self.metadata,
        }
        if self.score_parts is not None:
            data["score_parts"] = self.score_parts.to_dict()
        return data


@dataclass(frozen=True)
class RetrievalResult:
    """Structured result from retrieve()."""

    query: str
    items: list[RetrievalItem]
    context: str
    total_tokens: int
    budget_tokens: int | None
    tiers: dict[str, str]
    skipped_hubs: list[str] = field(default_factory=list)
    subgraph: dict[str, Any] | None = None

    def to_dict(self) -> dict[str, Any]:
        data: dict[str, Any] = {
            "query": self.query,
            "items": [item.to_dict() for item in self.items],
            "context": self.context,
            "total_tokens": self.total_tokens,
            "budget_tokens": self.budget_tokens,
            "tiers": dict(self.tiers),
            "skipped_hubs": list(self.skipped_hubs),
        }
        if self.subgraph is not None:
            data["subgraph"] = self.subgraph
        return data


@dataclass(frozen=True)
class SearchHit:
    """A ranked hit returned by search()."""

    id: str
    kind: str  # "entity" or "passage"
    type: str
    text: str
    score: float
    metadata: dict[str, Any] = field(default_factory=dict)

    def to_dict(self) -> dict[str, Any]:
        return {
            "id": self.id,
            "kind": self.kind,
            "type": self.type,
            "text": self.text,
            "score": _round6(self.score),
            "metadata": self.metadata,
        }


@dataclass(frozen=True)
class NeighborEntry:
    """An incident relation and adjacent node returned by neighbors()."""

    entity_id: str
    direction: str  # "out" or "in"
    relation_id: str
    relation_type: str
    revision: int
    edge: dict[str, Any]

    def to_dict(self) -> dict[str, Any]:
        return {
            "entity_id": self.entity_id,
            "direction": self.direction,
            "relation_id": self.relation_id,
            "relation_type": self.relation_type,
            "revision": self.revision,
            "edge": self.edge,
        }


@dataclass(frozen=True)
class PathResult:
    """Shortest path result between two entities."""

    from_id: str
    to_id: str
    found: bool
    nodes: list[str]
    edges: list[dict[str, Any]]
    hops: int

    def to_dict(self) -> dict[str, Any]:
        return {
            "from_id": self.from_id,
            "to_id": self.to_id,
            "found": self.found,
            "nodes": list(self.nodes),
            "edges": list(self.edges),
            "hops": self.hops,
        }


def _build_adjacency(
    edges: Sequence[Mapping[str, Any]],
) -> dict[str, list[tuple[str, Mapping[str, Any]]]]:
    adj: dict[str, list[tuple[str, Mapping[str, Any]]]] = {}
    for edge in edges:
        u = _edge_from(edge)
        v = _edge_to(edge)
        if not u or not v:
            continue
        adj.setdefault(u, []).append((v, edge))
        if u != v:
            adj.setdefault(v, []).append((u, edge))
    for node_id in adj:
        adj[node_id].sort(key=lambda pair: (pair[0], _edge_id(pair[1]), int(pair[1].get("revision", 0))))
    return adj


def _traverse_bfs(
    seed_scores: Mapping[str, float],
    adj: Mapping[str, list[tuple[str, Mapping[str, Any]]]],
    *,
    max_depth: int,
    max_nodes: int,
    skip_hubs: int,
) -> tuple[dict[str, float], dict[str, int], list[str]]:
    visited_depth: dict[str, int] = {}
    scores: dict[str, float] = {}
    skipped_hubs: list[str] = []
    queue: deque[tuple[str, int]] = deque()

    for nid in sorted(seed_scores.keys(), key=lambda k: (-seed_scores[k], k)):
        visited_depth[nid] = 0
        scores[nid] = seed_scores[nid]
        queue.append((nid, 0))

    while queue and len(visited_depth) <= max_nodes:
        curr, depth = queue.popleft()
        if depth >= max_depth:
            continue
        neighbors = adj.get(curr, [])
        if skip_hubs > 0 and len(neighbors) >= skip_hubs:
            if curr not in skipped_hubs:
                skipped_hubs.append(curr)
            continue
        for nxt, _edge in neighbors:
            if nxt not in visited_depth:
                if len(visited_depth) >= max_nodes:
                    break
                visited_depth[nxt] = depth + 1
                scores[nxt] = scores[curr] * 0.5
                queue.append((nxt, depth + 1))

    skipped_hubs.sort()
    return scores, visited_depth, skipped_hubs


def _traverse_dfs(
    seed_scores: Mapping[str, float],
    adj: Mapping[str, list[tuple[str, Mapping[str, Any]]]],
    *,
    max_depth: int,
    max_nodes: int,
    skip_hubs: int,
) -> tuple[dict[str, float], dict[str, int], list[str]]:
    visited_depth: dict[str, int] = {}
    scores: dict[str, float] = {}
    skipped_hubs: list[str] = []

    ordered_seeds = sorted(seed_scores.keys(), key=lambda k: (-seed_scores[k], k))
    for nid in ordered_seeds:
        if nid not in visited_depth and len(visited_depth) < max_nodes:
            visited_depth[nid] = 0
            scores[nid] = seed_scores[nid]

    stack: list[tuple[str, int]] = [(nid, 0) for nid in reversed(ordered_seeds) if nid in visited_depth]
    while stack and len(visited_depth) <= max_nodes:
        curr, depth = stack.pop()
        if depth >= max_depth:
            continue
        neighbors = adj.get(curr, [])
        if skip_hubs > 0 and len(neighbors) >= skip_hubs:
            if curr not in skipped_hubs:
                skipped_hubs.append(curr)
            continue
        for nxt, _edge in reversed(neighbors):
            if nxt not in visited_depth:
                if len(visited_depth) >= max_nodes:
                    break
                visited_depth[nxt] = depth + 1
                scores[nxt] = scores[curr] * 0.5
                stack.append((nxt, depth + 1))

    skipped_hubs.sort()
    return scores, visited_depth, skipped_hubs


def _traverse_ppr(
    seed_scores: Mapping[str, float],
    adj: Mapping[str, list[tuple[str, Mapping[str, Any]]]],
    *,
    max_depth: int,
    max_nodes: int,
    skip_hubs: int,
    damping: float = DEFAULT_PPR_DAMPING,
    iterations: int = DEFAULT_PPR_ITERATIONS,
) -> tuple[dict[str, float], dict[str, int], list[str]]:
    # Restrict reachable graph using BFS depth & hub skipping so PPR stays bounded and deterministic.
    _, hop_depths, skipped_hubs = _traverse_bfs(
        seed_scores, adj, max_depth=max_depth, max_nodes=max_nodes, skip_hubs=skip_hubs
    )
    skipped_set = set(skipped_hubs)
    nodes = sorted(hop_depths.keys())
    if not nodes:
        return {}, {}, skipped_hubs

    total_seed = sum(max(0.0, seed_scores.get(n, 0.0)) for n in nodes)
    if total_seed <= 0.0:
        personalization = {n: 1.0 / len(nodes) for n in nodes}
    else:
        personalization = {n: max(0.0, seed_scores.get(n, 0.0)) / total_seed for n in nodes}

    node_set = set(nodes)
    active_neighbors: dict[str, list[str]] = {}
    for n in nodes:
        if n in skipped_set:
            active_neighbors[n] = []
            continue
        nbrs = sorted({nxt for nxt, _e in adj.get(n, []) if nxt in node_set and nxt != n})
        active_neighbors[n] = nbrs

    rank = dict(personalization)
    for _ in range(iterations):
        next_rank = {n: (1.0 - damping) * personalization[n] for n in nodes}
        dangling_mass = 0.0
        for n in nodes:
            nbrs = active_neighbors[n]
            if not nbrs:
                dangling_mass += rank[n]
            else:
                share = damping * rank[n] / len(nbrs)
                for nxt in nbrs:
                    next_rank[nxt] += share
        if dangling_mass > 0.0:
            for n in nodes:
                next_rank[n] += damping * dangling_mass * personalization[n]
        rank = next_rank

    return rank, hop_depths, skipped_hubs


def _recency_factor(
    timestamp_ms: int | None,
    *,
    reference_ms: int | None,
    half_life_days: float | None,
) -> float:
    if half_life_days is None or half_life_days <= 0 or timestamp_ms is None or reference_ms is None:
        return 1.0
    age_days = max(0.0, (reference_ms - timestamp_ms) / 86_400_000.0)
    return 0.5 ** (age_days / half_life_days)


def _apply_diversity(
    items: list[RetrievalItem],
    diversity: float,
) -> list[RetrievalItem]:
    """Greedy MMR-style reranking balancing score and lexical dissimilarity."""
    if diversity <= 0.0 or len(items) <= 1:
        return items

    alpha = max(0.0, min(1.0, diversity))
    remaining = list(items)
    tokens_map = {item.id: tokenize(item.text) for item in items}
    selected: list[RetrievalItem] = []

    while remaining:
        best_idx = 0
        best_effective = -1e18
        best_penalty = 0.0
        for i, cand in enumerate(remaining):
            if not selected:
                penalty = 0.0
            else:
                max_sim = max(_jaccard_tokens(tokens_map[cand.id], tokens_map[prev.id]) for prev in selected)
                penalty = alpha * max_sim * abs(cand.score)
            effective = cand.score - penalty
            if effective > best_effective or (effective == best_effective and cand.id < remaining[best_idx].id):
                best_effective = effective
                best_idx = i
                best_penalty = penalty

        chosen = remaining.pop(best_idx)
        new_parts = None
        if chosen.score_parts is not None:
            new_parts = ScoreParts(
                seed_score=chosen.score_parts.seed_score,
                traversal_score=chosen.score_parts.traversal_score,
                rerank_score=chosen.score_parts.rerank_score,
                recency_factor=chosen.score_parts.recency_factor,
                diversity_penalty=best_penalty,
                total_score=chosen.score - best_penalty,
                seed_method=chosen.score_parts.seed_method,
                hop_distance=chosen.score_parts.hop_distance,
                hub_skipped=chosen.score_parts.hub_skipped,
            )
        selected.append(
            RetrievalItem(
                kind=chosen.kind,
                id=chosen.id,
                text=chosen.text,
                score=chosen.score - best_penalty,
                tokens=chosen.tokens,
                metadata=chosen.metadata,
                score_parts=new_parts,
            )
        )
    return selected


def _format_context(
    items: Sequence[RetrievalItem],
    *,
    numbered: bool,
    number_passages_only: bool,
) -> str:
    lines: list[str] = []
    idx = 1
    for item in items:
        prefix = "SOURCE" if item.kind == "source" else "GRAPH"
        if numbered and (not number_passages_only or item.kind == "source"):
            lines.append(f"[{idx}] {prefix} | {item.text}")
            idx += 1
        else:
            lines.append(f"{prefix} | {item.text}")
    return "\n".join(lines)


def _call_embedder_sync(embedder: Any, texts: Sequence[str]) -> list[list[float]]:
    result: Any
    if hasattr(embedder, "embed") and callable(embedder.embed):
        result = embedder.embed(list(texts))
    elif callable(embedder):
        result = embedder(list(texts))
    else:
        raise TypeError("embedder must implement embed(texts) or be callable")
    if inspect.isawaitable(result):
        raise ValueError("Async embedder passed to sync retrieve_from_data; use retrieve() async API")
    return [list(vec) for vec in result]


async def _call_embedder_async(embedder: Any, texts: Sequence[str]) -> list[list[float]]:
    result: Any
    if hasattr(embedder, "embed") and callable(embedder.embed):
        result = embedder.embed(list(texts))
    elif callable(embedder):
        result = embedder(list(texts))
    else:
        raise TypeError("embedder must implement embed(texts) or be callable")
    if inspect.isawaitable(result):
        result = await result
    return [list(vec) for vec in result]


def _extract_synonyms(schema: Any, synonyms: Mapping[str, Sequence[str]] | None) -> dict[str, list[str]]:
    merged: dict[str, list[str]] = {}
    if synonyms:
        for k, vals in synonyms.items():
            merged[k] = list(vals)
    if schema is not None:
        schema_syns = getattr(schema, "synonyms", None)
        if isinstance(schema_syns, Mapping):
            for k, vals in schema_syns.items():
                merged.setdefault(str(k), [])
                for v in vals:
                    sv = str(v)
                    if sv not in merged[str(k)]:
                        merged[str(k)].append(sv)
    return merged


def _seed_scores_without_traversal(
    *,
    seeds: str,
    seed_scores_override: Mapping[str, float] | None,
    node_map: Mapping[str, Mapping[str, Any]],
    sorted_node_ids: Sequence[str],
    query_embedding: Sequence[float] | None,
    node_embeddings: Mapping[str, Sequence[float]] | None,
    effective_query_tokens: Sequence[str],
    node_docs_tokens: Sequence[Sequence[str]],
) -> dict[str, float]:
    seed_scores_all: dict[str, float] = {}
    if seeds == "tigervector":
        if seed_scores_override is None:
            raise ValidationError(
                "seeds='tigervector' requires a GraphStore implementing vector_search().",
                field="seeds",
            )
        for nid, sc in seed_scores_override.items():
            if nid in node_map and sc > 0.0:
                seed_scores_all[nid] = float(sc)
    elif seeds == "embeddings" and query_embedding is not None and node_embeddings is not None:
        for nid in sorted_node_ids:
            vec = node_embeddings.get(nid)
            if vec is not None:
                sim = _cosine_similarity(query_embedding, vec)
                if sim > 0.0:
                    seed_scores_all[nid] = sim
    else:
        raw_bm25 = bm25_scores(effective_query_tokens, node_docs_tokens)
        for nid, sc in zip(sorted_node_ids, raw_bm25, strict=True):
            if sc > 0.0:
                seed_scores_all[nid] = sc
    return seed_scores_all


def _collect_passage_items(
    *,
    node_map: Mapping[str, Mapping[str, Any]],
    reachable_set: set[str],
    skipped_set: set[str],
    seed_scores: Mapping[str, float],
    trav_scores: Mapping[str, float],
    hop_depths: Mapping[str, int],
    allowed_sources: set[str] | None,
    ref_ms: int | None,
    half_life_days: float | None,
    seeds: str,
    explain: bool,
) -> list[RetrievalItem]:
    passage_candidates: list[RetrievalItem] = []
    for nid in sorted(reachable_set):
        node = node_map[nid]
        if not _is_passage_node(node):
            continue
        if allowed_sources:
            nsid = node.get("source_id")
            if isinstance(nsid, str) and nsid not in allowed_sources:
                continue
        text = str(node.get("text") or _extract_node_text(node)).strip()
        if not text:
            continue
        ts_ms = parse_timestamp_ms(node.get("event_time") or node.get("created_at"))
        rec = _recency_factor(ts_ms, reference_ms=ref_ms, half_life_days=half_life_days)
        seed_sc = seed_scores.get(nid, 0.0)
        trav_sc = trav_scores.get(nid, 0.0)
        base_sc = trav_sc * rec
        parts = (
            ScoreParts(
                seed_score=seed_sc,
                traversal_score=trav_sc,
                rerank_score=0.0,
                recency_factor=rec,
                diversity_penalty=0.0,
                total_score=base_sc,
                seed_method=seeds,
                hop_distance=hop_depths.get(nid, 0),
                hub_skipped=nid in skipped_set,
            )
            if explain
            else None
        )
        passage_candidates.append(
            RetrievalItem(
                kind="source",
                id=nid,
                text=_normalize_text(text),
                score=base_sc,
                tokens=estimate_tokens(text),
                metadata={
                    "source_id": node.get("source_id"),
                    "chunk_id": node.get("chunk_id") or nid,
                    "type": _extract_node_type(node),
                },
                score_parts=parts,
            )
        )
    return passage_candidates


def _collect_fact_items(
    *,
    visible_edges: Sequence[Mapping[str, Any]],
    node_map: Mapping[str, Mapping[str, Any]],
    reachable_set: set[str],
    skipped_set: set[str],
    seed_scores: Mapping[str, float],
    trav_scores: Mapping[str, float],
    hop_depths: Mapping[str, int],
    allowed_types: set[str] | None,
    ref_ms: int | None,
    half_life_days: float | None,
    seeds: str,
    explain: bool,
    depth: int,
) -> list[RetrievalItem]:
    fact_candidates: list[RetrievalItem] = []
    seen_edges: set[tuple[str, int]] = set()
    for edge in visible_edges:
        u = _edge_from(edge)
        v = _edge_to(edge)
        if u in skipped_set or v in skipped_set:
            continue
        if u not in reachable_set and v not in reachable_set:
            continue
        if allowed_types:
            u_type = _extract_node_type(node_map.get(u, {})).lower()
            v_type = _extract_node_type(node_map.get(v, {})).lower()
            if u_type not in allowed_types and v_type not in allowed_types:
                continue
        eid = _edge_id(edge)
        rev = int(edge.get("revision", 1))
        if (eid, rev) in seen_edges:
            continue
        seen_edges.add((eid, rev))
        text = _edge_text(edge, node_map)
        ts_ms = _edge_valid_from_ms(edge) or _edge_known_at_ms(edge)
        rec = _recency_factor(ts_ms, reference_ms=ref_ms, half_life_days=half_life_days)
        seed_sc = max(seed_scores.get(u, 0.0), seed_scores.get(v, 0.0))
        trav_sc = max(trav_scores.get(u, 0.0), trav_scores.get(v, 0.0))
        hop = min(hop_depths.get(u, depth + 1), hop_depths.get(v, depth + 1))
        base_sc = trav_sc * rec
        parts = (
            ScoreParts(
                seed_score=seed_sc,
                traversal_score=trav_sc,
                rerank_score=0.0,
                recency_factor=rec,
                diversity_penalty=0.0,
                total_score=base_sc,
                seed_method=seeds,
                hop_distance=hop,
                hub_skipped=(u in skipped_set or v in skipped_set),
            )
            if explain
            else None
        )
        fact_candidates.append(
            RetrievalItem(
                kind="graph",
                id=f"{eid}#{rev}" if eid else f"{u}->{v}#{rev}",
                text=text,
                score=base_sc,
                tokens=estimate_tokens(text),
                metadata={
                    "edge_id": eid,
                    "revision": rev,
                    "from_entity": u,
                    "to_entity": v,
                    "type": _edge_type(edge),
                    "is_current": edge.get("is_current", True),
                    "valid_from": edge.get("valid_from") or edge.get("event_time"),
                    "valid_to": edge.get("valid_to"),
                },
                score_parts=parts,
            )
        )
    return fact_candidates


def _with_rerank_score(item: RetrievalItem, rerank_score: float, new_score: float) -> RetrievalItem:
    new_parts = None
    if item.score_parts is not None:
        new_parts = ScoreParts(
            seed_score=item.score_parts.seed_score,
            traversal_score=item.score_parts.traversal_score,
            rerank_score=rerank_score,
            recency_factor=item.score_parts.recency_factor,
            diversity_penalty=0.0,
            total_score=new_score,
            seed_method=item.score_parts.seed_method,
            hop_distance=item.score_parts.hop_distance,
            hub_skipped=item.score_parts.hub_skipped,
        )
    return RetrievalItem(
        kind=item.kind,
        id=item.id,
        text=item.text,
        score=new_score,
        tokens=item.tokens,
        metadata=item.metadata,
        score_parts=new_parts,
    )


def _apply_rerank(
    all_candidates: list[RetrievalItem],
    *,
    rerank: str,
    effective_query_tokens: Sequence[str],
    query_embedding: Sequence[float] | None,
    node_embeddings: Mapping[str, Sequence[float]] | None,
    edge_embeddings: Mapping[str, Sequence[float]] | None,
) -> list[RetrievalItem]:
    updated: list[RetrievalItem] = []
    if rerank == "lexical" and all_candidates:
        rerank_vals = bm25_scores(effective_query_tokens, [tokenize(item.text) for item in all_candidates])
        for item, rr in zip(all_candidates, rerank_vals, strict=True):
            rec = item.score_parts.recency_factor if item.score_parts else 1.0
            new_score = (item.score + rr) if rec == 1.0 else (item.score + rr * rec)
            updated.append(_with_rerank_score(item, rr, new_score))
        return updated
    if rerank == "embeddings" and query_embedding is not None and all_candidates:
        for item in all_candidates:
            vec = (
                (node_embeddings or {}).get(item.id) if item.kind == "source" else (edge_embeddings or {}).get(item.id)
            )
            rr = _cosine_similarity(query_embedding, vec) if vec is not None else 0.0
            rec = item.score_parts.recency_factor if item.score_parts else 1.0
            new_score = item.score + max(0.0, rr) * rec
            updated.append(_with_rerank_score(item, max(0.0, rr), new_score))
        return updated
    return all_candidates


def _build_retrieval_from_embeddings(
    query: str,
    nodes: Sequence[Mapping[str, Any]],
    edges: Sequence[Mapping[str, Any]],
    *,
    seeds: str,
    traversal: str,
    rerank: str,
    depth: int,
    max_nodes: int,
    skip_hubs: int,
    types: Sequence[str] | None,
    relation_types: Sequence[str] | None,
    source_ids: Sequence[str] | None,
    as_of: str | int | float | datetime | None,
    known_at: str | int | float | datetime | None,
    valid_from: str | int | float | datetime | None,
    valid_to: str | int | float | datetime | None,
    valid_mode: str,
    include_invalidated: bool,
    include_subgraph: bool,
    diversity: float,
    half_life_days: float | None,
    reference_time: str | int | float | datetime | None,
    budget_tokens: int | None,
    max_passages: int | None,
    numbered: bool,
    number_passages_only: bool,
    explain: bool,
    schema: Any,
    synonyms: Mapping[str, Sequence[str]] | None,
    query_embedding: Sequence[float] | None,
    node_embeddings: Mapping[str, Sequence[float]] | None,
    edge_embeddings: Mapping[str, Sequence[float]] | None,
    seed_scores_override: Mapping[str, float] | None = None,
) -> RetrievalResult:
    if seeds not in VALID_SEEDS:
        raise ValueError(f"Invalid seeds tier {seeds!r}; expected one of {VALID_SEEDS}")
    if traversal not in VALID_TRAVERSALS:
        raise ValueError(f"Invalid traversal tier {traversal!r}; expected one of {VALID_TRAVERSALS}")
    if rerank not in VALID_RERANKS:
        raise ValueError(f"Invalid rerank tier {rerank!r}; expected one of {VALID_RERANKS}")
    if valid_mode not in VALID_VALID_MODES:
        raise ValueError(f"Invalid valid_mode {valid_mode!r}; expected one of {VALID_VALID_MODES}")

    as_of_ms = parse_timestamp_ms(as_of)
    known_at_ms = parse_timestamp_ms(known_at)
    valid_from_ms = parse_timestamp_ms(valid_from)
    valid_to_ms = parse_timestamp_ms(valid_to)
    ref_ms = parse_timestamp_ms(reference_time) if reference_time is not None else as_of_ms

    node_map: dict[str, Mapping[str, Any]] = {}
    for n in nodes:
        nid = _extract_node_id(n)
        if nid:
            node_map[nid] = n

    allowed_types = {t.lower() for t in types} if types else None
    allowed_sources = set(source_ids) if source_ids else None

    # Filter edges bitemporally.
    filtered_edges = [
        e
        for e in edges
        if is_edge_visible(
            e,
            as_of_ms=as_of_ms,
            known_at_ms=known_at_ms,
            valid_from_ms=valid_from_ms,
            valid_to_ms=valid_to_ms,
            valid_mode=valid_mode,
            include_invalidated=include_invalidated,
            relation_types=relation_types,
            source_ids=source_ids,
        )
    ]
    visible_edges = _dedupe_current_edges(filtered_edges, as_of_ms=as_of_ms, known_at_ms=known_at_ms)

    # Seed node scoring.
    base_query_tokens = tokenize(query)
    syn_map = _extract_synonyms(schema, synonyms)
    effective_query_tokens = (
        expand_query_synonyms(base_query_tokens, syn_map) if seeds == "synonyms" else base_query_tokens
    )

    sorted_node_ids = sorted(node_map.keys())
    node_docs_tokens = [tokenize(_extract_node_text(node_map[nid])) for nid in sorted_node_ids]

    seed_scores_all = _seed_scores_without_traversal(
        seeds=seeds,
        seed_scores_override=seed_scores_override,
        node_map=node_map,
        sorted_node_ids=sorted_node_ids,
        query_embedding=query_embedding,
        node_embeddings=node_embeddings,
        effective_query_tokens=effective_query_tokens,
        node_docs_tokens=node_docs_tokens,
    )

    # Fallback: if embeddings seed produced nothing, stay empty (no silent fake scores).
    # Filter seed candidates by source_ids for passage nodes if requested.
    seed_scores: dict[str, float] = {}
    for nid, sc in seed_scores_all.items():
        node = node_map[nid]
        if allowed_sources and _is_passage_node(node):
            nsid = node.get("source_id")
            if isinstance(nsid, str) and nsid not in allowed_sources:
                continue
        seed_scores[nid] = sc

    adj = _build_adjacency(visible_edges)
    if traversal == "bfs":
        trav_scores, hop_depths, skipped_hubs = _traverse_bfs(
            seed_scores, adj, max_depth=depth, max_nodes=max_nodes, skip_hubs=skip_hubs
        )
    elif traversal == "dfs":
        trav_scores, hop_depths, skipped_hubs = _traverse_dfs(
            seed_scores, adj, max_depth=depth, max_nodes=max_nodes, skip_hubs=skip_hubs
        )
    else:
        trav_scores, hop_depths, skipped_hubs = _traverse_ppr(
            seed_scores, adj, max_depth=depth, max_nodes=max_nodes, skip_hubs=skip_hubs
        )

    skipped_set = set(skipped_hubs)
    reachable_set = set(hop_depths.keys())

    # Collect candidate SOURCE passages and GRAPH facts.
    passage_candidates = _collect_passage_items(
        node_map=node_map,
        reachable_set=reachable_set,
        skipped_set=skipped_set,
        seed_scores=seed_scores,
        trav_scores=trav_scores,
        hop_depths=hop_depths,
        allowed_sources=allowed_sources,
        ref_ms=ref_ms,
        half_life_days=half_life_days,
        seeds=seeds,
        explain=explain,
    )
    fact_candidates = _collect_fact_items(
        visible_edges=visible_edges,
        node_map=node_map,
        reachable_set=reachable_set,
        skipped_set=skipped_set,
        seed_scores=seed_scores,
        trav_scores=trav_scores,
        hop_depths=hop_depths,
        allowed_types=allowed_types,
        ref_ms=ref_ms,
        half_life_days=half_life_days,
        seeds=seeds,
        explain=explain,
        depth=depth,
    )

    # Reranking.
    all_candidates = [*passage_candidates, *fact_candidates]
    updated = _apply_rerank(
        all_candidates,
        rerank=rerank,
        effective_query_tokens=effective_query_tokens,
        query_embedding=query_embedding,
        node_embeddings=node_embeddings,
        edge_embeddings=edge_embeddings,
    )
    passage_candidates = [i for i in updated if i.kind == "source"]
    fact_candidates = [i for i in updated if i.kind == "graph"]

    # Sort deterministically by (-score, id).
    passage_candidates.sort(key=lambda item: (-item.score, item.id))
    fact_candidates.sort(key=lambda item: (-item.score, item.id))

    if diversity > 0.0:
        passage_candidates = _apply_diversity(passage_candidates, diversity)
        fact_candidates = _apply_diversity(fact_candidates, diversity)

    if max_passages is not None:
        passage_candidates = passage_candidates[: max(0, max_passages)]

    # Pack SOURCE passages first, then GRAPH facts within budget_tokens.
    ordered_candidates = [*passage_candidates, *fact_candidates]
    packed: list[RetrievalItem] = []
    used_tokens = 0
    for item in ordered_candidates:
        if budget_tokens is not None and used_tokens + item.tokens > budget_tokens:
            continue
        packed.append(item)
        used_tokens += item.tokens

    # Ensure SOURCE items remain first in final output.
    packed_sources = [i for i in packed if i.kind == "source"]
    packed_facts = [i for i in packed if i.kind == "graph"]
    final_items = [*packed_sources, *packed_facts]

    context = _format_context(final_items, numbered=numbered, number_passages_only=number_passages_only)

    subgraph: dict[str, Any] | None = None
    if include_subgraph:
        sub_node_ids = sorted(reachable_set)
        sub_edges = [dict(e) for e in visible_edges if _edge_from(e) in reachable_set and _edge_to(e) in reachable_set]
        subgraph = {
            "nodes": [dict(node_map[nid]) for nid in sub_node_ids if nid in node_map],
            "edges": sub_edges,
        }

    return RetrievalResult(
        query=query,
        items=final_items,
        context=context,
        total_tokens=used_tokens,
        budget_tokens=budget_tokens,
        tiers={"seeds": seeds, "traversal": traversal, "rerank": rerank},
        skipped_hubs=skipped_hubs,
        subgraph=subgraph,
    )


def retrieve_from_data(
    query: str,
    nodes: Sequence[Mapping[str, Any]],
    edges: Sequence[Mapping[str, Any]],
    *,
    seeds: str = "synonyms",
    traversal: str = "bfs",
    rerank: str = "off",
    depth: int = 2,
    max_nodes: int = 100,
    skip_hubs: int = DEFAULT_SKIP_HUBS,
    types: Sequence[str] | None = None,
    relation_types: Sequence[str] | None = None,
    source_ids: Sequence[str] | None = None,
    as_of: str | int | float | datetime | None = None,
    known_at: str | int | float | datetime | None = None,
    valid_from: str | int | float | datetime | None = None,
    valid_to: str | int | float | datetime | None = None,
    valid_mode: str = "overlaps",
    include_invalidated: bool = False,
    include_subgraph: bool = False,
    diversity: float = 0.0,
    half_life_days: float | None = None,
    reference_time: str | int | float | datetime | None = None,
    budget_tokens: int | None = None,
    max_passages: int | None = None,
    numbered: bool = False,
    number_passages_only: bool = False,
    explain: bool = False,
    schema: Any = None,
    synonyms: Mapping[str, Sequence[str]] | None = None,
    embedder: Any = None,
) -> RetrievalResult:
    """Synchronous retrieval over in-memory node/edge collections."""
    query_vec: list[float] | None = None
    node_vecs: dict[str, list[float]] | None = None
    edge_vecs: dict[str, list[float]] | None = None

    if seeds == "tigervector":
        raise ValidationError(
            "seeds='tigervector' requires a GraphStore implementing vector_search(); use async retrieve().",
            field="seeds",
        )
    if (seeds == "embeddings" or rerank == "embeddings") and embedder is None:
        raise ValueError(f"embedder is required when seeds={seeds!r} or rerank={rerank!r}")

    if embedder is not None and (seeds == "embeddings" or rerank == "embeddings"):
        node_map = {_extract_node_id(n): n for n in nodes if _extract_node_id(n)}
        node_ids = sorted(node_map.keys())
        node_texts = [_extract_node_text(node_map[nid]) for nid in node_ids]
        edge_ids = [f"{_edge_id(e)}#{int(e.get('revision', 1))}" for e in edges]
        edge_texts = [_edge_text(e, node_map) for e in edges]
        vectors = _call_embedder_sync(embedder, [query, *node_texts, *edge_texts])
        query_vec = vectors[0]
        node_vecs = {nid: vec for nid, vec in zip(node_ids, vectors[1 : 1 + len(node_ids)], strict=False)}
        edge_vecs = {eid: vec for eid, vec in zip(edge_ids, vectors[1 + len(node_ids) :], strict=False)}

    return _build_retrieval_from_embeddings(
        query,
        nodes,
        edges,
        seeds=seeds,
        traversal=traversal,
        rerank=rerank,
        depth=depth,
        max_nodes=max_nodes,
        skip_hubs=skip_hubs,
        types=types,
        relation_types=relation_types,
        source_ids=source_ids,
        as_of=as_of,
        known_at=known_at,
        valid_from=valid_from,
        valid_to=valid_to,
        valid_mode=valid_mode,
        include_invalidated=include_invalidated,
        include_subgraph=include_subgraph,
        diversity=diversity,
        half_life_days=half_life_days,
        reference_time=reference_time,
        budget_tokens=budget_tokens,
        max_passages=max_passages,
        numbered=numbered,
        number_passages_only=number_passages_only,
        explain=explain,
        schema=schema,
        synonyms=synonyms,
        query_embedding=query_vec,
        node_embeddings=node_vecs,
        edge_embeddings=edge_vecs,
    )


def _flatten_record(record: Mapping[str, Any]) -> dict[str, Any]:
    out = dict(record)
    props = out.get("properties")
    if isinstance(props, Mapping):
        for k, v in props.items():
            out.setdefault(k, v)
    return out


async def _load_graph_from_store(store: Any, ns: str) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    nodes_res = store.match_nodes(ns, label=None)
    if inspect.isawaitable(nodes_res):
        nodes_res = await nodes_res
    edges_res = store.match_edges(ns, current_only=False)
    if inspect.isawaitable(edges_res):
        edges_res = await edges_res
    return [_flatten_record(n) for n in nodes_res], [_flatten_record(e) for e in edges_res]


async def retrieve(
    store: Any,
    ns: str,
    query: str,
    *,
    seeds: str = "synonyms",
    traversal: str = "bfs",
    rerank: str = "off",
    depth: int = 2,
    max_nodes: int = 100,
    skip_hubs: int = DEFAULT_SKIP_HUBS,
    types: Sequence[str] | None = None,
    relation_types: Sequence[str] | None = None,
    source_ids: Sequence[str] | None = None,
    as_of: str | int | float | datetime | None = None,
    known_at: str | int | float | datetime | None = None,
    valid_from: str | int | float | datetime | None = None,
    valid_to: str | int | float | datetime | None = None,
    valid_mode: str = "overlaps",
    include_invalidated: bool = False,
    include_subgraph: bool = False,
    diversity: float = 0.0,
    half_life_days: float | None = None,
    reference_time: str | int | float | datetime | None = None,
    budget_tokens: int | None = None,
    max_passages: int | None = None,
    numbered: bool = False,
    number_passages_only: bool = False,
    explain: bool = False,
    schema: Any = None,
    synonyms: Mapping[str, Sequence[str]] | None = None,
    embedder: Any = None,
) -> RetrievalResult:
    """Async retrieve() over any GraphStore implementing match_nodes/match_edges."""
    nodes, edges = await _load_graph_from_store(store, ns)
    query_vec: list[float] | None = None
    node_vecs: dict[str, list[float]] | None = None
    edge_vecs: dict[str, list[float]] | None = None
    seed_scores_override: dict[str, float] | None = None

    if seeds == "tigervector":
        vector_search_fn = getattr(store, "vector_search", None)
        if not callable(vector_search_fn):
            raise ValidationError(
                f"Store {type(store).__name__} does not support TigerVector vector_search().",
                field="seeds",
            )
        if embedder is None:
            raise ValidationError(
                "embedder is required when seeds='tigervector'.",
                field="embedder",
            )
        q_vectors = await _call_embedder_async(embedder, [query])
        query_vec = q_vectors[0]
        tv_res: Any = vector_search_fn(
            ns,
            query_vec,
            top_k=max_nodes,
            expand_depth=depth,
            max_neighbors=max_nodes,
            current_only=not include_invalidated,
            edge_types=list(relation_types) if relation_types else None,
        )
        if inspect.isawaitable(tv_res):
            tv_res = await tv_res
        seed_scores_override = {}
        for row in tv_res or []:
            if isinstance(row, Mapping):
                rnid = str(row.get("node_id") or row.get("id") or "")
                if rnid:
                    seed_scores_override[rnid] = float(row.get("score") or 0.0)

    if (seeds == "embeddings" or rerank == "embeddings") and embedder is None:
        raise ValueError(f"embedder is required when seeds={seeds!r} or rerank={rerank!r}")

    if embedder is not None and (seeds == "embeddings" or rerank == "embeddings"):
        node_map = {_extract_node_id(n): n for n in nodes if _extract_node_id(n)}
        node_ids = sorted(node_map.keys())
        node_texts = [_extract_node_text(node_map[nid]) for nid in node_ids]
        edge_ids = [f"{_edge_id(e)}#{int(e.get('revision', 1))}" for e in edges]
        edge_texts = [_edge_text(e, node_map) for e in edges]
        vectors = await _call_embedder_async(embedder, [query, *node_texts, *edge_texts])
        query_vec = vectors[0]
        node_vecs = {nid: vec for nid, vec in zip(node_ids, vectors[1 : 1 + len(node_ids)], strict=False)}
        edge_vecs = {eid: vec for eid, vec in zip(edge_ids, vectors[1 + len(node_ids) :], strict=False)}

    return _build_retrieval_from_embeddings(
        query,
        nodes,
        edges,
        seeds=seeds,
        traversal=traversal,
        rerank=rerank,
        depth=depth,
        max_nodes=max_nodes,
        skip_hubs=skip_hubs,
        types=types,
        relation_types=relation_types,
        source_ids=source_ids,
        as_of=as_of,
        known_at=known_at,
        valid_from=valid_from,
        valid_to=valid_to,
        valid_mode=valid_mode,
        include_invalidated=include_invalidated,
        include_subgraph=include_subgraph,
        diversity=diversity,
        half_life_days=half_life_days,
        reference_time=reference_time,
        budget_tokens=budget_tokens,
        max_passages=max_passages,
        numbered=numbered,
        number_passages_only=number_passages_only,
        explain=explain,
        schema=schema,
        synonyms=synonyms,
        query_embedding=query_vec,
        node_embeddings=node_vecs,
        edge_embeddings=edge_vecs,
        seed_scores_override=seed_scores_override,
    )


def search_from_data(
    query: str,
    nodes: Sequence[Mapping[str, Any]],
    *,
    kind: str = "all",
    types: Sequence[str] | None = None,
    limit: int = 20,
    synonyms: Mapping[str, Sequence[str]] | None = None,
) -> list[SearchHit]:
    """Ranked BM25 search across entities and/or passages."""
    allowed_types = {t.lower() for t in types} if types else None
    candidates: list[Mapping[str, Any]] = []
    for node in nodes:
        is_passage = _is_passage_node(node)
        if kind == "entities" and is_passage:
            continue
        if kind == "passages" and not is_passage:
            continue
        if allowed_types and _extract_node_type(node).lower() not in allowed_types:
            continue
        candidates.append(node)

    candidates.sort(key=_extract_node_id)
    q_tokens = expand_query_synonyms(tokenize(query), synonyms) if synonyms else tokenize(query)
    docs_tokens = [tokenize(_extract_node_text(n)) for n in candidates]
    scores = bm25_scores(q_tokens, docs_tokens)

    hits: list[SearchHit] = []
    for node, sc in zip(candidates, scores, strict=True):
        if sc <= 0.0:
            continue
        nid = _extract_node_id(node)
        is_passage = _is_passage_node(node)
        hits.append(
            SearchHit(
                id=nid,
                kind="passage" if is_passage else "entity",
                type=_extract_node_type(node),
                text=_extract_node_text(node),
                score=sc,
                metadata={
                    k: v
                    for k, v in node.items()
                    if k not in ("properties",) and isinstance(v, (str, int, float, bool, type(None)))
                },
            )
        )
    hits.sort(key=lambda h: (-h.score, h.id))
    return hits[: max(0, limit)]


async def search(
    store: Any,
    ns: str,
    query: str,
    *,
    kind: str = "all",
    types: Sequence[str] | None = None,
    limit: int = 20,
    synonyms: Mapping[str, Sequence[str]] | None = None,
) -> list[SearchHit]:
    nodes, _ = await _load_graph_from_store(store, ns)
    return search_from_data(query, nodes, kind=kind, types=types, limit=limit, synonyms=synonyms)


def neighbors_from_data(
    entity_id: str,
    edges: Sequence[Mapping[str, Any]],
    *,
    direction: str = "both",
    limit: int = 50,
    relation_types: Sequence[str] | None = None,
    as_of: str | int | float | datetime | None = None,
    known_at: str | int | float | datetime | None = None,
    include_invalidated: bool = False,
) -> list[NeighborEntry]:
    """List incident neighbors for an entity with direction and bitemporal filters."""
    if direction not in VALID_DIRECTIONS:
        raise ValueError(f"Invalid direction {direction!r}; expected one of {VALID_DIRECTIONS}")

    as_of_ms = parse_timestamp_ms(as_of)
    known_at_ms = parse_timestamp_ms(known_at)
    visible = _dedupe_current_edges(
        [
            e
            for e in edges
            if is_edge_visible(
                e,
                as_of_ms=as_of_ms,
                known_at_ms=known_at_ms,
                include_invalidated=include_invalidated,
                relation_types=relation_types,
            )
        ],
        as_of_ms=as_of_ms,
        known_at_ms=known_at_ms,
    )

    entries: list[NeighborEntry] = []
    for edge in visible:
        u = _edge_from(edge)
        v = _edge_to(edge)
        if direction in ("both", "out") and u == entity_id:
            entries.append(
                NeighborEntry(
                    entity_id=v,
                    direction="out",
                    relation_id=_edge_id(edge),
                    relation_type=_edge_type(edge),
                    revision=int(edge.get("revision", 1)),
                    edge=dict(edge),
                )
            )
        if direction in ("both", "in") and v == entity_id and (u != v or direction == "in"):
            entries.append(
                NeighborEntry(
                    entity_id=u,
                    direction="in",
                    relation_id=_edge_id(edge),
                    relation_type=_edge_type(edge),
                    revision=int(edge.get("revision", 1)),
                    edge=dict(edge),
                )
            )
    entries.sort(key=lambda e: (e.entity_id, e.relation_type, e.relation_id, e.revision))
    return entries[: max(0, limit)]


async def neighbors(
    store: Any,
    ns: str,
    entity_id: str,
    *,
    direction: str = "both",
    limit: int = 50,
    relation_types: Sequence[str] | None = None,
    as_of: str | int | float | datetime | None = None,
    known_at: str | int | float | datetime | None = None,
    include_invalidated: bool = False,
) -> list[NeighborEntry]:
    _, edges = await _load_graph_from_store(store, ns)
    return neighbors_from_data(
        entity_id,
        edges,
        direction=direction,
        limit=limit,
        relation_types=relation_types,
        as_of=as_of,
        known_at=known_at,
        include_invalidated=include_invalidated,
    )


def shortest_path_from_data(
    from_id: str,
    to_id: str,
    edges: Sequence[Mapping[str, Any]],
    *,
    max_depth: int = 6,
    relation_types: Sequence[str] | None = None,
    as_of: str | int | float | datetime | None = None,
    known_at: str | int | float | datetime | None = None,
    include_invalidated: bool = False,
) -> PathResult:
    """Deterministic BFS shortest path between two entities."""
    if from_id == to_id:
        return PathResult(from_id=from_id, to_id=to_id, found=True, nodes=[from_id], edges=[], hops=0)

    as_of_ms = parse_timestamp_ms(as_of)
    known_at_ms = parse_timestamp_ms(known_at)
    visible = _dedupe_current_edges(
        [
            e
            for e in edges
            if is_edge_visible(
                e,
                as_of_ms=as_of_ms,
                known_at_ms=known_at_ms,
                include_invalidated=include_invalidated,
                relation_types=relation_types,
            )
        ],
        as_of_ms=as_of_ms,
        known_at_ms=known_at_ms,
    )
    adj = _build_adjacency(visible)

    visited: set[str] = {from_id}
    queue: deque[tuple[str, list[str], list[dict[str, Any]]]] = deque([(from_id, [from_id], [])])
    while queue:
        curr, path_nodes, path_edges = queue.popleft()
        if len(path_edges) >= max_depth:
            continue
        for nxt, edge in adj.get(curr, []):
            if nxt in visited:
                continue
            new_nodes = [*path_nodes, nxt]
            new_edges = [*path_edges, dict(edge)]
            if nxt == to_id:
                return PathResult(
                    from_id=from_id,
                    to_id=to_id,
                    found=True,
                    nodes=new_nodes,
                    edges=new_edges,
                    hops=len(new_edges),
                )
            visited.add(nxt)
            queue.append((nxt, new_nodes, new_edges))

    return PathResult(from_id=from_id, to_id=to_id, found=False, nodes=[], edges=[], hops=-1)


async def shortest_path(
    store: Any,
    ns: str,
    from_id: str,
    to_id: str,
    *,
    max_depth: int = 6,
    relation_types: Sequence[str] | None = None,
    as_of: str | int | float | datetime | None = None,
    known_at: str | int | float | datetime | None = None,
    include_invalidated: bool = False,
) -> PathResult:
    _, edges = await _load_graph_from_store(store, ns)
    return shortest_path_from_data(
        from_id,
        to_id,
        edges,
        max_depth=max_depth,
        relation_types=relation_types,
        as_of=as_of,
        known_at=known_at,
        include_invalidated=include_invalidated,
    )
