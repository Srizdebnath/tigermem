from __future__ import annotations

from typing import Literal, get_args

from .errors import ValidationError

__all__ = [
    "CEILINGS",
    "LADDERS",
    "LEVELS",
    "PRESETS",
    "Capability",
    "ExtractionTier",
    "Level",
    "RerankTier",
    "SeedTier",
    "clamp",
    "require_level",
    "require_tier",
]

Level = Literal["light", "balanced", "max"]
ExtractionTier = Literal["off", "regex", "spacy", "llm"]
SeedTier = Literal["bm25", "synonyms", "embeddings", "tigervector"]
RerankTier = Literal["off", "lexical", "embeddings"]
Capability = Literal["extraction", "resolution", "contradiction", "seeds", "traversal", "rerank"]

LEVELS: tuple[str, ...] = get_args(Level)

LADDERS: dict[str, tuple[str, ...]] = {
    "extraction": get_args(ExtractionTier),
    "resolution": ("exact", "default", "fuzzy", "llm"),
    "contradiction": ("off", "warn", "supersede", "llm"),
    "seeds": get_args(SeedTier),
    "traversal": ("bfs", "dfs", "ppr"),
    "rerank": get_args(RerankTier),
}

PRESETS: dict[str, dict[str, str]] = {
    "light": {
        "extraction": "regex",
        "resolution": "exact",
        "contradiction": "warn",
        "seeds": "bm25",
        "traversal": "bfs",
        "rerank": "off",
    },
    "balanced": {
        "extraction": "spacy",
        "resolution": "default",
        "contradiction": "warn",
        "seeds": "synonyms",
        "traversal": "bfs",
        "rerank": "off",
    },
    "max": {
        "extraction": "llm",
        "resolution": "llm",
        "contradiction": "llm",
        "seeds": "embeddings",
        "traversal": "ppr",
        "rerank": "embeddings",
    },
}

CEILINGS: dict[str, dict[str, str]] = {
    "light": {
        "extraction": "regex",
        "resolution": "exact",
        "contradiction": "supersede",
        "seeds": "bm25",
        "traversal": "ppr",
        "rerank": "lexical",
    },
    "balanced": {
        "extraction": "spacy",
        "resolution": "fuzzy",
        "contradiction": "supersede",
        "seeds": "synonyms",
        "traversal": "ppr",
        "rerank": "lexical",
    },
    "max": {name: ladder[-1] for name, ladder in LADDERS.items()},
}


def require_level(field: str, level: object) -> None:
    """Reject any level outside light, balanced, or max."""
    if level not in LEVELS:
        raise ValidationError(f"{field} must be one of {', '.join(LEVELS)}, got {level!r}", field=field)


def require_tier(capability: str, tier: object, field: str | None = None) -> None:
    """Reject a tier name that is not on a capability's ladder."""
    ladder = LADDERS[capability]
    if tier not in ladder:
        named = field or capability
        raise ValidationError(f"{named} must be one of {', '.join(ladder)}, got {tier!r}", field=named)


def clamp(capability: str, tier: str, max_tier: str) -> str:
    """Lower a tier to the highest tier permitted by max_tier on capability's ladder."""
    ladder = LADDERS[capability]
    ceiling = CEILINGS[max_tier][capability]
    return tier if ladder.index(tier) <= ladder.index(ceiling) else ceiling
