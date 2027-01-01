from __future__ import annotations

import pytest

from tigermem.errors import ValidationError
from tigermem.tiers import CEILINGS, LADDERS, LEVELS, PRESETS, clamp, require_level, require_tier


def test_tier_tables_complete_and_valid() -> None:
    assert LEVELS == ("light", "balanced", "max")
    expected_caps = {"extraction", "resolution", "contradiction", "seeds", "traversal", "rerank"}
    assert set(LADDERS.keys()) == expected_caps
    for level in LEVELS:
        assert set(PRESETS[level].keys()) == expected_caps
        assert set(CEILINGS[level].keys()) == expected_caps
        for cap in expected_caps:
            assert PRESETS[level][cap] in LADDERS[cap]
            assert CEILINGS[level][cap] in LADDERS[cap]
    # balanced default preset requires no LLM and no embeddings
    assert PRESETS["balanced"]["extraction"] == "spacy"
    assert PRESETS["balanced"]["seeds"] == "synonyms"
    assert PRESETS["balanced"]["rerank"] == "off"
    assert CEILINGS["balanced"]["extraction"] == "spacy"
    assert CEILINGS["max"]["extraction"] == "llm"


def test_require_level_and_tier() -> None:
    for lvl in LEVELS:
        require_level("level", lvl)
    with pytest.raises(ValidationError) as exc:
        require_level("level", "ultra")
    assert exc.value.field == "level"

    require_tier("extraction", "regex")
    with pytest.raises(ValidationError) as exc2:
        require_tier("extraction", "turbo", field="ext")
    assert exc2.value.field == "ext"


def test_clamp() -> None:
    assert clamp("extraction", "llm", "balanced") == "spacy"
    assert clamp("extraction", "llm", "light") == "regex"
    assert clamp("extraction", "llm", "max") == "llm"
    assert clamp("extraction", "regex", "balanced") == "regex"
    assert clamp("resolution", "llm", "balanced") == "fuzzy"
    assert clamp("traversal", "ppr", "light") == "ppr"
    assert clamp("rerank", "embeddings", "balanced") == "lexical"
