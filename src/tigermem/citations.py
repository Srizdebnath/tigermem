"""Answerability and citation verification checks for grounded agent responses."""

from __future__ import annotations

import inspect
import re
from collections import deque
from dataclasses import dataclass, field
from typing import Any, Mapping, Sequence

from .retrieval import _build_adjacency, _extract_node_id, _extract_synonyms, tokenize

_STOPWORDS = frozenset(
    {
        "a",
        "an",
        "and",
        "are",
        "as",
        "at",
        "be",
        "by",
        "did",
        "do",
        "does",
        "for",
        "from",
        "has",
        "have",
        "how",
        "in",
        "is",
        "it",
        "of",
        "on",
        "or",
        "that",
        "the",
        "to",
        "was",
        "were",
        "what",
        "when",
        "where",
        "which",
        "who",
        "why",
        "with",
    }
)

_CITATION_BRACKET_RE = re.compile(r"\[([0-9]+(?:\s*,\s*[0-9]+)*)\]")


def _extract_query_terms(question: str) -> list[str]:
    seen: set[str] = set()
    terms: list[str] = []
    for tok in tokenize(question):
        if tok in _STOPWORDS or len(tok) < 2:
            continue
        if tok not in seen:
            seen.add(tok)
            terms.append(tok)
    return terms


def _node_term_bag(node: Mapping[str, Any], synonyms: Mapping[str, Sequence[str]]) -> set[str]:
    bag: set[str] = set()
    for key in ("name", "title", "id", "node_id", "type", "label"):
        val = node.get(key)
        if isinstance(val, str):
            bag.update(tokenize(val))
    aliases = node.get("aliases")
    if isinstance(aliases, (list, tuple)):
        for a in aliases:
            if isinstance(a, str):
                bag.update(tokenize(a))
    # Expand any matching synonym groups.
    expanded = set(bag)
    for key, values in synonyms.items():
        group = set(tokenize(key))
        for v in values:
            group.update(tokenize(v))
        if group & bag:
            expanded.update(group)
    return expanded


def _connected_components(
    target_ids: Sequence[str],
    adj: Mapping[str, list[tuple[str, Mapping[str, Any]]]],
    depth: int,
) -> list[list[str]]:
    if not target_ids:
        return []
    targets = sorted(set(target_ids))
    target_set = set(targets)

    # Build reachability edges between targets within `depth` hops.
    t_adj: dict[str, set[str]] = {tid: set() for tid in targets}
    for start in targets:
        visited: dict[str, int] = {start: 0}
        queue: deque[tuple[str, int]] = deque([(start, 0)])
        while queue:
            curr, d = queue.popleft()
            if d >= depth:
                continue
            for nxt, _ in adj.get(curr, []):
                if nxt not in visited:
                    visited[nxt] = d + 1
                    if nxt in target_set and nxt != start:
                        t_adj[start].add(nxt)
                        t_adj[nxt].add(start)
                    queue.append((nxt, d + 1))

    seen: set[str] = set()
    components: list[list[str]] = []
    for tid in targets:
        if tid in seen:
            continue
        comp: list[str] = []
        q: deque[str] = deque([tid])
        seen.add(tid)
        while q:
            curr = q.popleft()
            comp.append(curr)
            for nxt in sorted(t_adj[curr]):
                if nxt not in seen:
                    seen.add(nxt)
                    q.append(nxt)
        components.append(sorted(comp))
    return components


@dataclass(frozen=True)
class AnswerabilityReport:
    """Result of check_answerable()."""

    question: str
    answerable: bool
    coverage: float
    matched_terms: list[str]
    missing_terms: list[str]
    entity_ids: list[str]
    connected: bool
    components: list[list[str]]
    reasons: list[str] = field(default_factory=list)

    def to_dict(self) -> dict[str, Any]:
        return {
            "question": self.question,
            "answerable": self.answerable,
            "coverage": round(self.coverage, 6),
            "matched_terms": list(self.matched_terms),
            "missing_terms": list(self.missing_terms),
            "entity_ids": list(self.entity_ids),
            "connected": self.connected,
            "components": [list(c) for c in self.components],
            "reasons": list(self.reasons),
        }


def check_answerable_from_data(
    question: str,
    nodes: Sequence[Mapping[str, Any]],
    edges: Sequence[Mapping[str, Any]],
    *,
    terms: Sequence[str] | None = None,
    depth: int = 2,
    min_coverage: float = 0.5,
    schema: Any = None,
    synonyms: Mapping[str, Sequence[str]] | None = None,
) -> AnswerabilityReport:
    """Check ontology/term coverage and graph connectivity for a question."""
    target_terms = list(terms) if terms is not None else _extract_query_terms(question)
    # Normalize target terms while preserving deterministic unique order.
    norm_terms: list[str] = []
    seen_terms: set[str] = set()
    for t in target_terms:
        cleaned = t.strip().lower()
        if cleaned and cleaned not in seen_terms:
            seen_terms.add(cleaned)
            norm_terms.append(cleaned)

    if not norm_terms:
        return AnswerabilityReport(
            question=question,
            answerable=False,
            coverage=0.0,
            matched_terms=[],
            missing_terms=[],
            entity_ids=[],
            connected=False,
            components=[],
            reasons=["no_terms_extracted"],
        )

    syn_map = _extract_synonyms(schema, synonyms)
    node_bags: list[tuple[str, set[str]]] = []
    for node in nodes:
        nid = _extract_node_id(node)
        if not nid:
            continue
        node_bags.append((nid, _node_term_bag(node, syn_map)))
    node_bags.sort(key=lambda pair: pair[0])

    matched_terms: list[str] = []
    missing_terms: list[str] = []
    matched_entities: set[str] = set()

    for term in norm_terms:
        term_toks = set(tokenize(term))
        if not term_toks:
            missing_terms.append(term)
            continue
        hit_ids = [nid for nid, bag in node_bags if term_toks.issubset(bag)]
        if hit_ids:
            matched_terms.append(term)
            matched_entities.update(hit_ids)
        else:
            missing_terms.append(term)

    coverage = len(matched_terms) / len(norm_terms)
    active_edges = [e for e in edges if e.get("is_current", True) is not False]
    adj = _build_adjacency(active_edges)
    entity_ids = sorted(matched_entities)
    components = _connected_components(entity_ids, adj, depth=max(1, depth))
    connected = len(components) <= 1 and len(entity_ids) > 0

    reasons: list[str] = []
    if coverage < min_coverage:
        reasons.append(f"insufficient_coverage:{coverage:.2f}<{min_coverage:.2f}")
    if missing_terms:
        reasons.append(f"missing_terms:{','.join(missing_terms)}")
    if len(entity_ids) > 1 and not connected:
        reasons.append(f"disconnected_entities:{len(components)}_components")
    if not entity_ids:
        reasons.append("no_matching_entities")

    answerable = coverage >= min_coverage and connected
    return AnswerabilityReport(
        question=question,
        answerable=answerable,
        coverage=coverage,
        matched_terms=matched_terms,
        missing_terms=missing_terms,
        entity_ids=entity_ids,
        connected=connected,
        components=components,
        reasons=reasons,
    )


async def check_answerable(
    store: Any,
    ns: str,
    question: str,
    *,
    terms: Sequence[str] | None = None,
    depth: int = 2,
    min_coverage: float = 0.5,
    schema: Any = None,
    synonyms: Mapping[str, Sequence[str]] | None = None,
) -> AnswerabilityReport:
    """Async check_answerable() over any GraphStore implementing match_nodes/match_edges."""
    nodes = store.match_nodes(ns, label=None)
    if inspect.isawaitable(nodes):
        nodes = await nodes
    edges = store.match_edges(ns, current_only=True)
    if inspect.isawaitable(edges):
        edges = await edges
    return check_answerable_from_data(
        question,
        list(nodes),
        list(edges),
        terms=terms,
        depth=depth,
        min_coverage=min_coverage,
        schema=schema,
        synonyms=synonyms,
    )


@dataclass(frozen=True)
class CitationIssue:
    """A single citation verification finding."""

    code: str
    index: int | None
    message: str

    def to_dict(self) -> dict[str, Any]:
        return {"code": self.code, "index": self.index, "message": self.message}


@dataclass(frozen=True)
class CitationReport:
    """Result of check_citations()."""

    valid: bool
    cited_indices: list[int]
    valid_indices: list[int]
    invalid_indices: list[int]
    unused_indices: list[int]
    issues: list[CitationIssue]
    coverage: float

    def to_dict(self) -> dict[str, Any]:
        return {
            "valid": self.valid,
            "cited_indices": list(self.cited_indices),
            "valid_indices": list(self.valid_indices),
            "invalid_indices": list(self.invalid_indices),
            "unused_indices": list(self.unused_indices),
            "issues": [issue.to_dict() for issue in self.issues],
            "coverage": round(self.coverage, 6),
        }


def _extract_citation_indices(text: str) -> list[int]:
    indices: list[int] = []
    for match in _CITATION_BRACKET_RE.finditer(text):
        raw_group = match.group(1)
        for part in raw_group.split(","):
            part = part.strip()
            if part.isdigit():
                indices.append(int(part))
    return indices


def _evidence_text(item: Any) -> str:
    if isinstance(item, str):
        return item
    if isinstance(item, Mapping):
        for key in ("quote", "text", "content", "summary"):
            val = item.get(key)
            if isinstance(val, str):
                return val
        return ""
    for attr in ("quote", "text", "content", "summary"):
        val = getattr(item, attr, None)
        if isinstance(val, str):
            return val
    return ""


def check_citations(
    answer: str,
    evidence: Sequence[Any],
    *,
    require_citations: bool = False,
    check_overlap: bool = False,
) -> CitationReport:
    """Verify [n] citations in a generated answer against 1-indexed evidence records."""
    cited_raw = _extract_citation_indices(answer)
    cited_indices = sorted(set(cited_raw))
    max_idx = len(evidence)

    valid_indices: list[int] = []
    invalid_indices: list[int] = []
    issues: list[CitationIssue] = []

    for idx in cited_indices:
        if 1 <= idx <= max_idx:
            valid_indices.append(idx)
        else:
            invalid_indices.append(idx)
            issues.append(
                CitationIssue(
                    code="citation_out_of_range",
                    index=idx,
                    message=f"Citation [{idx}] does not exist (evidence count: {max_idx}).",
                )
            )

    if require_citations and not cited_indices:
        issues.append(
            CitationIssue(
                code="missing_citations",
                index=None,
                message="Answer contains no [n] citations.",
            )
        )

    if check_overlap and valid_indices:
        # Check sentence-level lexical overlap with cited evidence.
        sentences = [s.strip() for s in re.split(r"(?<=[.!?])\s+", answer) if s.strip()]
        for sent in sentences:
            sent_cites = [i for i in _extract_citation_indices(sent) if 1 <= i <= max_idx]
            if not sent_cites:
                continue
            sent_clean = _CITATION_BRACKET_RE.sub("", sent)
            sent_terms = {t for t in tokenize(sent_clean) if t not in _STOPWORDS and len(t) >= 2}
            if not sent_terms:
                continue
            ev_terms: set[str] = set()
            for ci in sent_cites:
                ev_terms.update(
                    t for t in tokenize(_evidence_text(evidence[ci - 1])) if t not in _STOPWORDS
                )
            if not (sent_terms & ev_terms):
                issues.append(
                    CitationIssue(
                        code="unsupported_citation",
                        index=sent_cites[0],
                        message=f"Citation {sent_cites} shares no content terms with claim: {sent_clean.strip()[:80]}",
                    )
                )

    unused_indices = [i for i in range(1, max_idx + 1) if i not in valid_indices]
    coverage = (len(valid_indices) / max_idx) if max_idx > 0 else 0.0
    valid = not any(
        issue.code in ("citation_out_of_range", "missing_citations", "unsupported_citation")
        for issue in issues
    )
    return CitationReport(
        valid=valid,
        cited_indices=cited_indices,
        valid_indices=valid_indices,
        invalid_indices=invalid_indices,
        unused_indices=unused_indices,
        issues=issues,
        coverage=coverage,
    )
