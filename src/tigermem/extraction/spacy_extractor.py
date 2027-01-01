"""Optional spaCy NER extractor wrapper.

Falls back cleanly with a coded ``missing_package`` or ``model_not_found`` error
when ``spacy`` or the requested language model is not installed.
"""

from __future__ import annotations

import importlib.util
from typing import Any

from tigermem.extraction.regex_extractor import (
    ExtractedEntity,
    ExtractionBundle,
    extract_with_regex,
)

_SPACY_LABEL_MAP: dict[str, str] = {
    "PERSON": "Person",
    "ORG": "Organization",
    "GPE": "Location",
    "LOC": "Location",
    "FAC": "Location",
    "PRODUCT": "Product",
    "EVENT": "Event",
    "WORK_OF_ART": "Work",
    "LAW": "Law",
    "NORP": "Group",
    "LANGUAGE": "Language",
}


class SpacyExtractionError(RuntimeError):
    """Coded error raised when optional spaCy extraction cannot run."""

    def __init__(
        self,
        message: str,
        *,
        code: str = "missing_package",
        field: str | None = "spacy",
        hint: str | None = None,
        retryable: bool = False,
    ) -> None:
        super().__init__(message)
        self.code = code
        self.field = field
        self.hint = hint
        self.retryable = retryable


def is_spacy_available() -> bool:
    """Return True if the optional ``spacy`` package is importable."""
    return importlib.util.find_spec("spacy") is not None


def _load_spacy_model(model: str) -> Any:
    if not is_spacy_available():
        raise SpacyExtractionError(
            "Optional package 'spacy' is not installed.",
            code="missing_package",
            field="spacy",
            hint="Install the optional NER extra: pip install 'tigermem[ner]'",
            retryable=False,
        )
    import spacy  # type: ignore[import-not-found]

    try:
        return spacy.load(model)
    except OSError as exc:
        raise SpacyExtractionError(
            f"spaCy model '{model}' is not installed.",
            code="model_not_found",
            field="model",
            hint=f"Download the model with: python -m spacy download {model}",
            retryable=False,
        ) from exc


class SpacyExtractor:
    """Combines spaCy NER entities with deterministic regex relation/date extraction."""

    tier: str = "spacy"

    def __init__(self, model: str = "en_core_web_sm", *, nlp: Any | None = None) -> None:
        self.model = model
        self._nlp = nlp

    def _ensure_nlp(self) -> Any:
        if self._nlp is None:
            self._nlp = _load_spacy_model(self.model)
        return self._nlp

    def extract(
        self,
        text: str,
        *,
        base_offset: int = 0,
        passes: tuple[str, ...] = ("entities", "relations", "preferences", "decisions"),
    ) -> ExtractionBundle:
        nlp = self._ensure_nlp()
        base = extract_with_regex(text, base_offset=base_offset, passes=passes)
        bundle = ExtractionBundle(
            entities=list(base.entities),
            relations=list(base.relations),
            preferences=list(base.preferences),
            decisions=list(base.decisions),
            dates=list(base.dates),
            tier="spacy",
        )

        if "entities" in passes:
            doc = nlp(text)
            by_key: dict[str, int] = {e.name.casefold(): i for i, e in enumerate(bundle.entities)}
            for ent in doc.ents:
                mapped_type = _SPACY_LABEL_MAP.get(ent.label_)
                if mapped_type is None:
                    continue
                name = ent.text.strip()
                if not name:
                    continue
                candidate = ExtractedEntity(
                    name=name,
                    type=mapped_type,
                    quote=ent.text,
                    start_offset=base_offset + ent.start_char,
                    end_offset=base_offset + ent.end_char,
                    confidence=0.85,
                )
                key = name.casefold()
                if key in by_key:
                    bundle.entities[by_key[key]] = candidate
                else:
                    by_key[key] = len(bundle.entities)
                    bundle.entities.append(candidate)
            bundle.entities.sort(key=lambda e: (e.start_offset, e.name))

        return bundle


def extract_with_spacy(
    text: str,
    *,
    model: str = "en_core_web_sm",
    base_offset: int = 0,
    passes: tuple[str, ...] = ("entities", "relations", "preferences", "decisions"),
) -> ExtractionBundle:
    """Convenience wrapper for :class:`SpacyExtractor`."""
    return SpacyExtractor(model=model).extract(text, base_offset=base_offset, passes=passes)
