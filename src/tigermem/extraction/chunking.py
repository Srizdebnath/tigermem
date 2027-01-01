"""Deterministic token-, character-, and markdown-heading-aware chunking.

All emitted chunks preserve exact `[start_offset, end_offset)` character slices
into the normalized source text so evidence quotes can be verified cleanly.
"""

from __future__ import annotations

from dataclasses import dataclass
import importlib.util
import re
from typing import Literal

ChunkMode = Literal["tokens", "markdown", "chars"]

_TOKEN_RE = re.compile(r"\w+|[^\w\s]", re.UNICODE)
_HEADING_RE = re.compile(r"^(#{1,6})[ \t]+(.+?)[ \t]*#*[ \t]*$")
_FENCE_RE = re.compile(r"^[ \t]*(`{3,}|~{3,})")


@dataclass(frozen=True)
class Chunk:
    """A contiguous span of normalized source text with provenance metadata."""

    index: int
    text: str
    start_offset: int
    end_offset: int
    token_count: int
    section: str | None = None
    heading_level: int | None = None


def normalize_source_text(text: str) -> str:
    """Normalize line endings to LF and strip a leading UTF-8 BOM."""
    if text.startswith("\ufeff"):
        text = text[1:]
    return text.replace("\r\n", "\n").replace("\r", "\n")


def _load_tiktoken_encoding(model: str | None = None):
    if importlib.util.find_spec("tiktoken") is None:
        return None
    import tiktoken  # type: ignore[import-not-found]

    if model:
        try:
            return tiktoken.encoding_for_model(model)
        except KeyError:
            pass
    return tiktoken.get_encoding("cl100k_base")


def count_tokens(text: str, model: str | None = None) -> int:
    """Count tokens using optional ``tiktoken`` or deterministic regex fallback."""
    if not text:
        return 0
    enc = _load_tiktoken_encoding(model)
    if enc is not None:
        return len(enc.encode(text))
    return len(_TOKEN_RE.findall(text))


def _token_spans(text: str) -> list[tuple[int, int]]:
    return [m.span() for m in _TOKEN_RE.finditer(text)]


def _chunk_by_tokens(
    normalized: str,
    base_offset: int,
    max_tokens: int,
    overlap_tokens: int,
    section: str | None,
    heading_level: int | None,
    start_index: int,
    model: str | None,
) -> list[Chunk]:
    if not normalized:
        return []
    spans = _token_spans(normalized)
    if not spans:
        return []

    enc = _load_tiktoken_encoding(model)
    chunks: list[Chunk] = []
    step = max_tokens - overlap_tokens
    pos = 0
    idx = start_index

    while pos < len(spans):
        end_pos = min(pos + max_tokens, len(spans))
        start_char = spans[pos][0]
        end_char = spans[end_pos - 1][1]
        slice_text = normalized[start_char:end_char]
        tok_count = len(enc.encode(slice_text)) if enc is not None else (end_pos - pos)
        chunks.append(
            Chunk(
                index=idx,
                text=slice_text,
                start_offset=base_offset + start_char,
                end_offset=base_offset + end_char,
                token_count=tok_count,
                section=section,
                heading_level=heading_level,
            )
        )
        idx += 1
        if end_pos >= len(spans):
            break
        pos += step

    return chunks


def _chunk_by_chars(
    normalized: str,
    max_chars: int,
    overlap_chars: int,
    start_index: int = 0,
) -> list[Chunk]:
    if not normalized:
        return []
    length = len(normalized)
    chunks: list[Chunk] = []
    start = 0
    idx = start_index

    while start < length:
        end = min(start + max_chars, length)
        if end < length:
            ws = normalized.rfind(" ", start + 1, end)
            nl = normalized.rfind("\n", start + 1, end)
            boundary = max(ws, nl)
            if boundary > start + max_chars // 2:
                end = boundary
        slice_text = normalized[start:end]
        if slice_text:
            chunks.append(
                Chunk(
                    index=idx,
                    text=slice_text,
                    start_offset=start,
                    end_offset=end,
                    token_count=count_tokens(slice_text),
                    section=None,
                    heading_level=None,
                )
            )
            idx += 1
        if end >= length:
            break
        next_start = max(start + 1, end - overlap_chars)
        start = next_start

    return chunks


@dataclass
class _MarkdownSection:
    start_offset: int
    end_offset: int
    section: str | None
    heading_level: int | None


def _split_markdown_sections(normalized: str) -> list[_MarkdownSection]:
    lines = normalized.splitlines(keepends=True)
    sections: list[_MarkdownSection] = []
    heading_stack: list[tuple[int, str]] = []
    current_start = 0
    current_section: str | None = None
    current_level: int | None = None
    in_fence = False
    fence_char = ""
    fence_len = 0
    offset = 0

    for line in lines:
        line_no_nl = line.rstrip("\n")
        fence_match = _FENCE_RE.match(line_no_nl)
        if fence_match:
            marker = fence_match.group(1)
            if not in_fence:
                in_fence = True
                fence_char = marker[0]
                fence_len = len(marker)
            elif marker[0] == fence_char and len(marker) >= fence_len:
                in_fence = False
                fence_char = ""
                fence_len = 0
        elif not in_fence:
            heading_match = _HEADING_RE.match(line_no_nl)
            if heading_match:
                if offset > current_start:
                    body = normalized[current_start:offset]
                    if body.strip():
                        sections.append(
                            _MarkdownSection(
                                start_offset=current_start,
                                end_offset=offset,
                                section=current_section,
                                heading_level=current_level,
                            )
                        )
                level = len(heading_match.group(1))
                title = heading_match.group(2).strip()
                while heading_stack and heading_stack[-1][0] >= level:
                    heading_stack.pop()
                heading_stack.append((level, title))
                current_start = offset
                current_section = " > ".join(item[1] for item in heading_stack)
                current_level = level
        offset += len(line)

    if offset > current_start:
        body = normalized[current_start:offset]
        if body.strip():
            sections.append(
                _MarkdownSection(
                    start_offset=current_start,
                    end_offset=offset,
                    section=current_section,
                    heading_level=current_level,
                )
            )

    return sections


def chunk_text(
    text: str,
    *,
    mode: ChunkMode = "tokens",
    max_tokens: int = 512,
    overlap_tokens: int = 64,
    max_chars: int | None = None,
    overlap_chars: int = 0,
    model: str | None = None,
) -> list[Chunk]:
    """Split text into deterministic chunks preserving exact offsets.

    Args:
        text: Raw input text (normalized via ``normalize_source_text``).
        mode: ``"tokens"``, ``"markdown"``, or ``"chars"``.
        max_tokens: Maximum tokens per chunk for token/markdown modes.
        overlap_tokens: Token overlap between consecutive chunks.
        max_chars: Maximum characters per chunk (required for ``"chars"`` mode).
        overlap_chars: Character overlap between consecutive chunks in ``"chars"`` mode.
        model: Optional model hint for ``tiktoken`` encoding lookup.
    """
    if mode not in ("tokens", "markdown", "chars"):
        raise ValueError(f"Unsupported chunking mode: {mode!r}. Expected 'tokens', 'markdown', or 'chars'.")
    if max_tokens <= 0:
        raise ValueError("max_tokens must be positive.")
    if overlap_tokens < 0 or overlap_tokens >= max_tokens:
        raise ValueError("overlap_tokens must satisfy 0 <= overlap_tokens < max_tokens.")

    normalized = normalize_source_text(text)
    if not normalized.strip():
        return []

    if mode == "chars":
        effective_max = max_chars if max_chars is not None else max_tokens * 4
        if effective_max <= 0:
            raise ValueError("max_chars must be positive.")
        if overlap_chars < 0 or overlap_chars >= effective_max:
            raise ValueError("overlap_chars must satisfy 0 <= overlap_chars < max_chars.")
        return _chunk_by_chars(normalized, effective_max, overlap_chars)

    if mode == "tokens":
        return _chunk_by_tokens(
            normalized=normalized,
            base_offset=0,
            max_tokens=max_tokens,
            overlap_tokens=overlap_tokens,
            section=None,
            heading_level=None,
            start_index=0,
            model=model,
        )

    # mode == "markdown"
    sections = _split_markdown_sections(normalized)
    result: list[Chunk] = []
    for sec in sections:
        slice_text = normalized[sec.start_offset : sec.end_offset]
        sub_chunks = _chunk_by_tokens(
            normalized=slice_text,
            base_offset=sec.start_offset,
            max_tokens=max_tokens,
            overlap_tokens=overlap_tokens,
            section=sec.section,
            heading_level=sec.heading_level,
            start_index=len(result),
            model=model,
        )
        result.extend(sub_chunks)
    return result


def verify_quote_offset(source_text: str, quote: str, start_offset: int, end_offset: int) -> bool:
    """Return True if ``source_text[start_offset:end_offset] == quote``."""
    if start_offset < 0 or end_offset < start_offset or end_offset > len(source_text):
        return False
    return source_text[start_offset:end_offset] == quote
