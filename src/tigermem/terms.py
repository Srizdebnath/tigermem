"""Ontology term and synonym normalization and matching."""

from __future__ import annotations

import re
import unicodedata
from dataclasses import dataclass
from typing import Iterable, Literal

TermKind = Literal["entity_type", "relation_type", "entity"]
MatchKind = Literal["canonical", "alias", "synonym"]

_SEP_RE = re.compile(r"[\s_\-/]+")
_NON_TOKEN_RE = re.compile(r"[^\w+#.]+", re.UNICODE)
_TOKEN_RE = re.compile(r"\.[A-Za-z0-9_]+|[A-Za-z0-9_][A-Za-z0-9_+#.-]*", re.UNICODE)


def normalize_term(text: str) -> str:
    """Normalize a term for case- and separator-insensitive matching.

    Applies NFC/NFKC normalization, casefolding, and collapses whitespace,
    underscores, hyphens, and slashes into single spaces while preserving
    technical symbols such as ``C++``, ``C#``, and ``.NET``.
    """
    if not isinstance(text, str):
        return ""
    norm = unicodedata.normalize("NFKC", unicodedata.normalize("NFC", text))
    norm = norm.casefold()
    norm = _SEP_RE.sub(" ", norm)
    return norm.strip()


def tokenize_term(text: str) -> list[str]:
    """Split text into normalized word tokens preserving symbols like C++, C#, .NET."""
    norm = normalize_term(text)
    if not norm:
        return []
    tokens: list[str] = []
    for raw in _TOKEN_RE.findall(norm):
        cleaned = raw.strip(".,;:!?()[]{}\"'`")
        if cleaned:
            tokens.append(cleaned)
    return tokens


def _tokenize_with_spans(text: str) -> list[tuple[str, int, int]]:
    """Return ``(normalized_token, start, end)`` spans in original text."""
    spans: list[tuple[str, int, int]] = []
    for m in _TOKEN_RE.finditer(text):
        raw = m.group(0)
        start, end = m.start(), m.end()
        left_trim = len(raw) - len(raw.lstrip(".,;:!?()[]{}\"'`"))
        right_trim = len(raw) - len(raw.rstrip(".,;:!?()[]{}\"'`"))
        start += left_trim
        end -= right_trim
        if start >= end:
            continue
        tok = normalize_term(text[start:end])
        if tok:
            spans.append((tok, start, end))
    return spans


@dataclass(frozen=True)
class TermEntry:
    """A canonical ontology term with optional aliases, synonyms, and definition."""

    canonical: str
    kind: TermKind = "entity_type"
    aliases: tuple[str, ...] = ()
    synonyms: tuple[str, ...] = ()
    definition: str | None = None


@dataclass(frozen=True)
class TermMatch:
    """A matched ontology term from lookup or query expansion."""

    canonical: str
    kind: TermKind
    matched_surface: str
    match_kind: MatchKind
    span: tuple[int, int] | None = None
    score: float = 1.0


class TermIndex:
    """Fast normalized lookup and longest-match query expansion over ontology terms."""

    def __init__(self, entries: Iterable[TermEntry] = ()) -> None:
        self._entries: list[TermEntry] = list(entries)
        self._by_norm: dict[str, list[tuple[TermEntry, MatchKind]]] = {}
        self._max_ngram: int = 1
        self._equivalents: dict[str, set[str]] = {}

        for entry in self._entries:
            canon_norm = normalize_term(entry.canonical)
            if canon_norm:
                self._register(canon_norm, entry, "canonical")
            eq = self._equivalents.setdefault(canon_norm, set())
            eq.add(entry.canonical)

            for alias in entry.aliases:
                an = normalize_term(alias)
                if an:
                    self._register(an, entry, "alias")
                    eq.add(alias)

            for syn in entry.synonyms:
                sn = normalize_term(syn)
                if sn:
                    self._register(sn, entry, "synonym")
                    eq.add(syn)

    def _register(self, norm: str, entry: TermEntry, match_kind: MatchKind) -> None:
        bucket = self._by_norm.setdefault(norm, [])
        # Avoid duplicate (canonical, kind, match_kind)
        if not any(e.canonical == entry.canonical and e.kind == entry.kind for e, _ in bucket):
            bucket.append((entry, match_kind))
        ngram_len = len(norm.split())
        if ngram_len > self._max_ngram:
            self._max_ngram = ngram_len

    def __len__(self) -> int:
        return len(self._entries)

    def lookup(self, text: str, *, kind: TermKind | None = None) -> list[TermMatch]:
        """Find exact normalized ontology matches for ``text``."""
        norm = normalize_term(text)
        if not norm:
            return []
        hits = self._by_norm.get(norm, [])
        out: list[TermMatch] = []
        for entry, match_kind in hits:
            if kind is not None and entry.kind != kind:
                continue
            score = 1.0 if match_kind == "canonical" else 0.95
            out.append(
                TermMatch(
                    canonical=entry.canonical,
                    kind=entry.kind,
                    matched_surface=text,
                    match_kind=match_kind,
                    score=score,
                )
            )
        return out

    def expand_query(self, query: str, *, kind: TermKind | None = None) -> list[TermMatch]:
        """Find all non-overlapping longest-match ontology terms inside ``query``."""
        spans = _tokenize_with_spans(query)
        if not spans:
            return []

        matches: list[TermMatch] = []
        seen: set[tuple[str, TermKind, int, int]] = set()
        i = 0
        n = len(spans)
        while i < n:
            matched_len = 0
            max_len = min(self._max_ngram, n - i)
            for length in range(max_len, 0, -1):
                candidate = " ".join(spans[k][0] for k in range(i, i + length))
                hits = self._by_norm.get(candidate)
                if not hits:
                    continue
                filtered = [h for h in hits if kind is None or h[0].kind == kind]
                if not filtered:
                    continue
                start_char = spans[i][1]
                end_char = spans[i + length - 1][2]
                surface = query[start_char:end_char]
                for entry, match_kind in filtered:
                    key = (entry.canonical, entry.kind, start_char, end_char)
                    if key in seen:
                        continue
                    seen.add(key)
                    matches.append(
                        TermMatch(
                            canonical=entry.canonical,
                            kind=entry.kind,
                            matched_surface=surface,
                            match_kind=match_kind,
                            span=(start_char, end_char),
                            score=1.0 if match_kind == "canonical" else 0.95,
                        )
                    )
                matched_len = length
                break
            i += matched_len if matched_len > 0 else 1
        return matches

    def expand_terms(self, text: str) -> list[str]:
        """Return all canonical names, aliases, and synonyms equivalent to ``text``."""
        norm = normalize_term(text)
        if not norm:
            return []
        hits = self._by_norm.get(norm, [])
        if not hits:
            return [text]
        out: list[str] = []
        seen: set[str] = set()
        for entry, _ in hits:
            eq_key = normalize_term(entry.canonical)
            for val in sorted(self._equivalents.get(eq_key, set())):
                if val not in seen:
                    seen.add(val)
                    out.append(val)
        return out

    def match_score(self, left: str, right: str) -> float:
        """Compute normalized similarity between two term strings in ``[0.0, 1.0]``."""
        nl = normalize_term(left)
        nr = normalize_term(right)
        if not nl or not nr:
            return 0.0
        if nl == nr:
            return 1.0

        left_canons = {e.canonical for e, _ in self._by_norm.get(nl, [])}
        right_canons = {e.canonical for e, _ in self._by_norm.get(nr, [])}
        if left_canons and right_canons and (left_canons & right_canons):
            return 0.95

        tl = set(tokenize_term(left))
        tr = set(tokenize_term(right))
        if not tl or not tr:
            return 0.0
        return len(tl & tr) / len(tl | tr)


def similarity(left: str, right: str) -> float:
    """Compute Dice/bigram + token similarity between two strings in ``[0.0, 1.0]``."""
    nl = normalize_term(left)
    nr = normalize_term(right)
    if not nl or not nr:
        return 0.0
    if nl == nr:
        return 1.0
    if len(nl) < 2 or len(nr) < 2:
        return 0.0
    bg_l = {nl[i : i + 2] for i in range(len(nl) - 1)}
    bg_r = {nr[i : i + 2] for i in range(len(nr) - 1)}
    dice = (2.0 * len(bg_l & bg_r)) / (len(bg_l) + len(bg_r))
    tl = set(tokenize_term(left))
    tr = set(tokenize_term(right))
    jacc = len(tl & tr) / len(tl | tr) if (tl and tr) else 0.0
    return max(dice, jacc)


__all__ = [
    "MatchKind",
    "TermEntry",
    "TermIndex",
    "TermKind",
    "TermMatch",
    "normalize_term",
    "similarity",
    "tokenize_term",
]
