"""Free, deterministic regex extractor for entities, relations, preferences, decisions, and dates."""

from __future__ import annotations

from dataclasses import dataclass, field
import re
from typing import Any

_STOP_WORDS = frozenset(
    {
        "a",
        "an",
        "the",
        "this",
        "that",
        "these",
        "those",
        "it",
        "its",
        "he",
        "she",
        "they",
        "we",
        "you",
        "i",
        "when",
        "where",
        "what",
        "which",
        "who",
        "whom",
        "why",
        "how",
        "after",
        "before",
        "during",
        "since",
        "until",
        "while",
        "because",
        "although",
        "however",
        "therefore",
        "meanwhile",
        "moreover",
        "furthermore",
        "instead",
        "also",
        "then",
        "now",
        "today",
        "tomorrow",
        "yesterday",
        "here",
        "there",
        "yes",
        "no",
        "not",
        "but",
        "and",
        "or",
        "for",
        "nor",
        "so",
        "yet",
        "if",
        "else",
        "in",
        "on",
        "at",
        "to",
        "from",
        "by",
        "with",
        "about",
        "into",
        "over",
        "under",
        "note",
        "summary",
        "decision",
        "example",
        "section",
    }
)

_ORG_SUFFIX_RE = re.compile(
    r"\b(?:Inc\.?|Incorporated|LLC|L\.L\.C\.|Ltd\.?|Limited|Corp\.?|Corporation|"
    r"GmbH|PLC|Labs|Technologies|Systems|Software|Foundation|Group|Holdings|Co\.?)\b"
)

_MONTHS = {
    "january": 1,
    "jan": 1,
    "february": 2,
    "feb": 2,
    "march": 3,
    "mar": 3,
    "april": 4,
    "apr": 4,
    "may": 5,
    "june": 6,
    "jun": 6,
    "july": 7,
    "jul": 7,
    "august": 8,
    "aug": 8,
    "september": 9,
    "sep": 9,
    "sept": 9,
    "october": 10,
    "oct": 10,
    "november": 11,
    "nov": 11,
    "december": 12,
    "dec": 12,
}

_DATE_PATTERNS: list[tuple[str, re.Pattern[str]]] = [
    (
        "iso_datetime",
        re.compile(r"\b(\d{4}-\d{2}-\d{2}T\d{2}:\d{2}(?::\d{2})?(?:\.\d+)?(?:Z|[+-]\d{2}:?\d{2})?)\b"),
    ),
    ("iso_date", re.compile(r"\b(\d{4})-(\d{2})-(\d{2})\b")),
    (
        "month_day_year",
        re.compile(
            r"\b(January|Jan|February|Feb|March|Mar|April|Apr|May|June|Jun|July|Jul|"
            r"August|Aug|September|Sep|Sept|October|Oct|November|Nov|December|Dec)"
            r"\.?\s+(\d{1,2})(?:st|nd|rd|th)?,?\s+(\d{4})\b",
            re.IGNORECASE,
        ),
    ),
    (
        "day_month_year",
        re.compile(
            r"\b(\d{1,2})(?:st|nd|rd|th)?\s+"
            r"(January|Jan|February|Feb|March|Mar|April|Apr|May|June|Jun|July|Jul|"
            r"August|Aug|September|Sep|Sept|October|Oct|November|Nov|December|Dec)"
            r"\.?,?\s+(\d{4})\b",
            re.IGNORECASE,
        ),
    ),
    ("quarter_year", re.compile(r"\bQ([1-4])\s+(\d{4})\b", re.IGNORECASE)),
    ("slash_date", re.compile(r"\b(\d{4})/(\d{2})/(\d{2})\b")),
]

# Symbol-bearing tech tokens (e.g. C++, C#, .NET, Node.js)
_TECH_SYMBOL_RE = re.compile(
    r"(?<![A-Za-z0-9_])(?:\.NET|C\+\+|C#|F#|Node\.js|Next\.js|Vue\.js|React\.js|ASP\.NET|"
    r"Objective-C|PL/SQL|GraphQL|PostgreSQL|MySQL|SQLite|TigerGraph|TigerVector|DuckDB|Redis|MongoDB|Kafka|Kubernetes)(?![A-Za-z0-9_])"
)

# Org phrases ending with legal/org suffix
_ORG_ENTITY_RE = re.compile(
    r"\b([A-Z][A-Za-z0-9&'-]*(?:\s+[A-Z][A-Za-z0-9&'-]*){0,4}\s+"
    r"(?:Inc\.?|Incorporated|LLC|Ltd\.?|Limited|Corp\.?|Corporation|GmbH|PLC|Labs|Technologies|Systems|Software|Foundation))\b"
)

# Capitalized proper noun phrases (1-4 tokens)
_PROPER_NOUN_RE = re.compile(r"\b([A-Z][a-zA-Z0-9]+(?:[ \t]+[A-Z][a-zA-Z0-9]+){0,3})\b")

_EMAIL_RE = re.compile(r"\b([A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,})\b")

# Subject pattern for relation/preference/decision sentences
_SUBJ = r"([A-Z][A-Za-z0-9_.+#-]*(?:[ \t]+[A-Z][A-Za-z0-9_.+#-]*){0,3})"
_OBJ = r"([A-Z.][A-Za-z0-9_.+#-]*(?:[ \t]+(?!(?:since|in|on|from|until|using|with|because|while|when|where|which|who|that|and|but|for|as|by|at|of|into|over|under|after|before|during)\b)[A-Za-z0-9_.+#-]+){0,4}|C\+\+|C#|\.NET)"

_RELATION_RULES: list[tuple[str, re.Pattern[str]]] = [
    ("CO_FOUNDED", re.compile(rf"\b{_SUBJ}\s+co[- ]founded\s+{_OBJ}", re.ASCII)),
    ("FOUNDED", re.compile(rf"\b{_SUBJ}\s+founded\s+{_OBJ}", re.ASCII)),
    ("WORKS_AT", re.compile(rf"\b{_SUBJ}\s+(?:works?\s+(?:at|for)|joined)\s+{_OBJ}", re.ASCII)),
    ("LEADS", re.compile(rf"\b{_SUBJ}\s+(?:leads?|manages?|heads?)\s+{_OBJ}", re.ASCII)),
    ("ACQUIRED", re.compile(rf"\b{_SUBJ}\s+acquired\s+{_OBJ}", re.ASCII)),
    ("OWNS", re.compile(rf"\b{_SUBJ}\s+owns?\s+{_OBJ}", re.ASCII)),
    ("REPORTS_TO", re.compile(rf"\b{_SUBJ}\s+reports?\s+to\s+{_OBJ}", re.ASCII)),
    ("PARTNERED_WITH", re.compile(rf"\b{_SUBJ}\s+partnered\s+with\s+{_OBJ}", re.ASCII)),
    ("DEPENDS_ON", re.compile(rf"\b{_SUBJ}\s+(?:depends?|relies?)\s+on\s+{_OBJ}", re.ASCII)),
    ("MIGRATED_TO", re.compile(rf"\b{_SUBJ}\s+migrated(?:\s+from\s+[A-Za-z0-9_.+#-]+)?\s+to\s+{_OBJ}", re.ASCII)),
    ("REPLACED", re.compile(rf"\b{_SUBJ}\s+replaced\s+{_OBJ}", re.ASCII)),
    ("CREATED", re.compile(rf"\b{_SUBJ}\s+(?:built|created|authored|designed|developed)\s+{_OBJ}", re.ASCII)),
    ("USES", re.compile(rf"\b{_SUBJ}\s+uses?\s+{_OBJ}", re.ASCII)),
    ("LOCATED_IN", re.compile(rf"\b{_SUBJ}\s+(?:is\s+)?(?:located|based|headquartered)\s+in\s+{_OBJ}", re.ASCII)),
]

_PREFERENCE_RULES: list[tuple[str, float, re.Pattern[str]]] = [
    (
        "prefer",
        0.8,
        re.compile(rf"\b{_SUBJ}\s+(?:prefers?|likes?|loves?|favors?)\s+([A-Za-z0-9_.+# -]{{2,60}}?)(?=[.,;\n]|$)", re.ASCII),
    ),
    (
        "avoid",
        0.8,
        re.compile(
            rf"\b{_SUBJ}\s+(?:dislikes?|hates?|avoids?|rejects?)\s+([A-Za-z0-9_.+# -]{{2,60}}?)(?=[.,;\n]|$)",
            re.ASCII,
        ),
    ),
]

_DECISION_SENTENCE_RE = re.compile(
    rf"\b{_SUBJ}\s+decided\s+to\s+([^.\n;]{{4,160}})",
    re.ASCII,
)
_DECISION_HEADING_RE = re.compile(r"^(?:Decision|ADR)[:\s-]+([^.\n]{4,160})", re.IGNORECASE | re.MULTILINE)


@dataclass(frozen=True)
class ExtractedEntity:
    name: str
    type: str
    aliases: tuple[str, ...] = ()
    properties: dict[str, Any] = field(default_factory=dict)
    quote: str = ""
    start_offset: int = 0
    end_offset: int = 0
    confidence: float = 0.7


@dataclass(frozen=True)
class ExtractedRelation:
    from_name: str
    type: str
    to_name: str
    from_type: str = "Entity"
    to_type: str = "Entity"
    properties: dict[str, Any] = field(default_factory=dict)
    event_time: str | None = None
    quote: str = ""
    start_offset: int = 0
    end_offset: int = 0
    confidence: float = 0.75


@dataclass(frozen=True)
class ExtractedPreference:
    subject_name: str
    stance: str
    key: str
    value: str
    strength: float = 0.8
    quote: str = ""
    start_offset: int = 0
    end_offset: int = 0
    confidence: float = 0.75


@dataclass(frozen=True)
class ExtractedDecision:
    title: str
    summary: str
    actor_name: str | None = None
    status: str = "accepted"
    outcome: str | None = None
    quote: str = ""
    start_offset: int = 0
    end_offset: int = 0
    confidence: float = 0.75


@dataclass(frozen=True)
class ExtractedDate:
    raw: str
    normalized: str
    kind: str
    start_offset: int
    end_offset: int


@dataclass
class ExtractionBundle:
    entities: list[ExtractedEntity] = field(default_factory=list)
    relations: list[ExtractedRelation] = field(default_factory=list)
    preferences: list[ExtractedPreference] = field(default_factory=list)
    decisions: list[ExtractedDecision] = field(default_factory=list)
    dates: list[ExtractedDate] = field(default_factory=list)
    tier: str = "regex"


def _strip_trailing_punct(name: str) -> str:
    return name.strip().rstrip(".,;:!?\"')(")


def _is_stop_phrase(phrase: str) -> bool:
    tokens = phrase.strip().split()
    if not tokens:
        return True
    return all(tok.lower().strip(".,;:!?") in _STOP_WORDS for tok in tokens)


def _infer_entity_type(name: str) -> str:
    if _EMAIL_RE.fullmatch(name):
        return "Email"
    if _ORG_SUFFIX_RE.search(name):
        return "Organization"
    if _TECH_SYMBOL_RE.fullmatch(name):
        return "Technology"
    return "Entity"


def _clean_obj_phrase(raw: str) -> str:
    cleaned = _strip_trailing_punct(raw)
    # Trim trailing common prepositions/conjunctions
    words = cleaned.split()
    while words and words[-1].lower() in {"and", "or", "the", "a", "an", "in", "on", "at", "for", "to", "with", "by", "of"}:
        words.pop()
    return " ".join(words)


def extract_dates(text: str, *, base_offset: int = 0) -> list[ExtractedDate]:
    """Deterministically extract and normalize dates/event times from text."""
    found: list[ExtractedDate] = []
    seen_spans: list[tuple[int, int]] = []

    def _overlaps(s: int, e: int) -> bool:
        return any(not (e <= rs or s >= re_) for rs, re_ in seen_spans)

    for kind, pattern in _DATE_PATTERNS:
        for match in pattern.finditer(text):
            s, e = match.span()
            if _overlaps(s, e):
                continue
            raw = match.group(0)
            if kind == "iso_datetime":
                normalized = raw
            elif kind == "iso_date":
                y, m, d = int(match.group(1)), int(match.group(2)), int(match.group(3))
                if not (1 <= m <= 12 and 1 <= d <= 31):
                    continue
                normalized = f"{y:04d}-{m:02d}-{d:02d}"
            elif kind == "slash_date":
                y, m, d = int(match.group(1)), int(match.group(2)), int(match.group(3))
                if not (1 <= m <= 12 and 1 <= d <= 31):
                    continue
                normalized = f"{y:04d}-{m:02d}-{d:02d}"
            elif kind == "month_day_year":
                m = _MONTHS[match.group(1).lower()]
                d = int(match.group(2))
                y = int(match.group(3))
                if not (1 <= d <= 31):
                    continue
                normalized = f"{y:04d}-{m:02d}-{d:02d}"
            elif kind == "day_month_year":
                d = int(match.group(1))
                m = _MONTHS[match.group(2).lower()]
                y = int(match.group(3))
                if not (1 <= d <= 31):
                    continue
                normalized = f"{y:04d}-{m:02d}-{d:02d}"
            elif kind == "quarter_year":
                q = int(match.group(1))
                y = int(match.group(2))
                start_month = (q - 1) * 3 + 1
                normalized = f"{y:04d}-{start_month:02d}-01"
            else:
                normalized = raw
            seen_spans.append((s, e))
            found.append(
                ExtractedDate(
                    raw=raw,
                    normalized=normalized,
                    kind=kind,
                    start_offset=base_offset + s,
                    end_offset=base_offset + e,
                )
            )

    found.sort(key=lambda d: d.start_offset)
    return found


def _nearest_date_for_span(dates: list[ExtractedDate], start: int, end: int) -> str | None:
    if not dates:
        return None
    for d in dates:
        if d.start_offset >= start and d.start_offset - end <= 120:
            return d.normalized
    return None


def extract_with_regex(
    text: str,
    *,
    base_offset: int = 0,
    passes: tuple[str, ...] = ("entities", "relations", "preferences", "decisions"),
) -> ExtractionBundle:
    """Run deterministic regex extraction over text."""
    bundle = ExtractionBundle(tier="regex")
    dates = extract_dates(text, base_offset=base_offset)
    bundle.dates = dates

    entity_map: dict[str, ExtractedEntity] = {}

    def _add_entity(name: str, etype: str, quote: str, s: int, e: int, confidence: float = 0.7) -> None:
        cleaned = _strip_trailing_punct(name)
        if not cleaned or len(cleaned) < 2 or _is_stop_phrase(cleaned):
            return
        key = cleaned.casefold()
        existing = entity_map.get(key)
        if existing is None or (existing.type == "Entity" and etype != "Entity"):
            entity_map[key] = ExtractedEntity(
                name=cleaned,
                type=etype,
                quote=quote,
                start_offset=base_offset + s,
                end_offset=base_offset + e,
                confidence=confidence,
            )

    if "entities" in passes:
        for match in _EMAIL_RE.finditer(text):
            _add_entity(match.group(1), "Email", match.group(0), match.start(), match.end(), 0.95)
        for match in _TECH_SYMBOL_RE.finditer(text):
            _add_entity(match.group(0), "Technology", match.group(0), match.start(), match.end(), 0.9)
        for match in _ORG_ENTITY_RE.finditer(text):
            _add_entity(match.group(1), "Organization", match.group(0), match.start(), match.end(), 0.85)
        for match in _PROPER_NOUN_RE.finditer(text):
            raw_name = match.group(1)
            # Skip month names alone
            if raw_name.lower() in _MONTHS:
                continue
            _add_entity(raw_name, _infer_entity_type(raw_name), match.group(0), match.start(), match.end(), 0.65)

    if "relations" in passes:
        seen_rels: set[tuple[str, str, str]] = set()
        for rel_type, pattern in _RELATION_RULES:
            for match in pattern.finditer(text):
                subj = _strip_trailing_punct(match.group(1))
                obj = _clean_obj_phrase(match.group(2))
                if not subj or not obj or _is_stop_phrase(subj) or _is_stop_phrase(obj):
                    continue
                if subj.casefold() == obj.casefold():
                    continue
                rkey = (subj.casefold(), rel_type, obj.casefold())
                if rkey in seen_rels:
                    continue
                seen_rels.add(rkey)
                s, e = match.span()
                event_time = _nearest_date_for_span(dates, base_offset + s, base_offset + e)
                bundle.relations.append(
                    ExtractedRelation(
                        from_name=subj,
                        from_type=_infer_entity_type(subj),
                        type=rel_type,
                        to_name=obj,
                        to_type=_infer_entity_type(obj),
                        event_time=event_time,
                        quote=match.group(0),
                        start_offset=base_offset + s,
                        end_offset=base_offset + e,
                        confidence=0.75,
                    )
                )
                if "entities" in passes:
                    _add_entity(subj, _infer_entity_type(subj), match.group(0), s, e, 0.75)
                    _add_entity(obj, _infer_entity_type(obj), match.group(0), s, e, 0.75)

    if "preferences" in passes:
        for stance, strength, pattern in _PREFERENCE_RULES:
            for match in pattern.finditer(text):
                subj = _strip_trailing_punct(match.group(1))
                val = _clean_obj_phrase(match.group(2))
                if not subj or not val or _is_stop_phrase(subj) or _is_stop_phrase(val):
                    continue
                s, e = match.span()
                bundle.preferences.append(
                    ExtractedPreference(
                        subject_name=subj,
                        stance=stance,
                        key="preference",
                        value=val,
                        strength=strength,
                        quote=match.group(0),
                        start_offset=base_offset + s,
                        end_offset=base_offset + e,
                        confidence=0.75,
                    )
                )
                if "entities" in passes:
                    _add_entity(subj, _infer_entity_type(subj), match.group(0), s, e, 0.75)

    if "decisions" in passes:
        for match in _DECISION_SENTENCE_RE.finditer(text):
            actor = _strip_trailing_punct(match.group(1))
            action = _strip_trailing_punct(match.group(2))
            if _is_stop_phrase(actor) or not action:
                continue
            s, e = match.span()
            bundle.decisions.append(
                ExtractedDecision(
                    actor_name=actor,
                    title=action[:120],
                    summary=match.group(0).strip(),
                    status="accepted",
                    quote=match.group(0),
                    start_offset=base_offset + s,
                    end_offset=base_offset + e,
                    confidence=0.75,
                )
            )
        for match in _DECISION_HEADING_RE.finditer(text):
            title = _strip_trailing_punct(match.group(1))
            if not title:
                continue
            s, e = match.span()
            bundle.decisions.append(
                ExtractedDecision(
                    actor_name=None,
                    title=title[:120],
                    summary=match.group(0).strip(),
                    status="accepted",
                    quote=match.group(0),
                    start_offset=base_offset + s,
                    end_offset=base_offset + e,
                    confidence=0.8,
                )
            )

    bundle.entities = sorted(entity_map.values(), key=lambda ent: (ent.start_offset, ent.name))
    return bundle


class RegexExtractor:
    """Object wrapper around :func:`extract_with_regex`."""

    tier: str = "regex"

    def extract(
        self,
        text: str,
        *,
        base_offset: int = 0,
        passes: tuple[str, ...] = ("entities", "relations", "preferences", "decisions"),
    ) -> ExtractionBundle:
        return extract_with_regex(text, base_offset=base_offset, passes=passes)
