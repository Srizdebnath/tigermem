"""TigerMem extraction subsystem (chunking, regex, optional spaCy NER, and LLM)."""

from __future__ import annotations

from tigermem.extraction.chunking import (
    Chunk,
    chunk_text,
    count_tokens,
    normalize_source_text,
    verify_quote_offset,
)
from tigermem.extraction.llm_extractor import (
    DEFAULT_PASSES,
    DEFAULT_PROMPTS,
    LLMExtractionError,
    LLMExtractor,
    PromptTemplate,
    extract_with_llm,
    map_llm_error,
    redact_secrets,
)
from tigermem.extraction.regex_extractor import (
    ExtractedDate,
    ExtractedDecision,
    ExtractedEntity,
    ExtractedPreference,
    ExtractedRelation,
    ExtractionBundle,
    RegexExtractor,
    extract_dates,
    extract_with_regex,
)
from tigermem.extraction.spacy_extractor import (
    SpacyExtractor,
    extract_with_spacy,
    is_spacy_available,
)

__all__ = [
    "DEFAULT_PASSES",
    "DEFAULT_PROMPTS",
    "Chunk",
    "ExtractedDate",
    "ExtractedDecision",
    "ExtractedEntity",
    "ExtractedPreference",
    "ExtractedRelation",
    "ExtractionBundle",
    "LLMExtractionError",
    "LLMExtractor",
    "PromptTemplate",
    "RegexExtractor",
    "SpacyExtractor",
    "chunk_text",
    "count_tokens",
    "extract_dates",
    "extract_with_llm",
    "extract_with_regex",
    "extract_with_spacy",
    "is_spacy_available",
    "map_llm_error",
    "normalize_source_text",
    "redact_secrets",
    "verify_quote_offset",
]
