"""Structured LLM extraction tier with custom prompts and coded error mapping."""

from __future__ import annotations

import json
import math
import re
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from typing import Any, Protocol

from tigermem.extraction.regex_extractor import (
    ExtractedDecision,
    ExtractedEntity,
    ExtractedPreference,
    ExtractedRelation,
    ExtractionBundle,
    extract_dates,
)

DEFAULT_PASSES: tuple[str, ...] = ("entities", "relations", "preferences", "decisions")

_SECRET_RE = re.compile(
    r"(?:Bearer\s+[A-Za-z0-9\-._~+/]+=*|sk-[A-Za-z0-9_\-]{12,}|api[_-]?key[\"']?\s*[:=]\s*[\"']?[A-Za-z0-9_\-]{8,})",
    re.IGNORECASE,
)
_JSON_FENCE_RE = re.compile(r"```(?:json)?\s*([\s\S]*?)```", re.IGNORECASE)


def redact_secrets(message: str) -> str:
    """Redact bearer tokens and API keys from error messages."""
    return _SECRET_RE.sub("[REDACTED]", message)


class LLMExtractionError(RuntimeError):
    """Coded error raised for LLM extraction failures."""

    def __init__(
        self,
        message: str,
        *,
        code: str = "extraction_failed",
        field: str | None = None,
        hint: str | None = None,
        retryable: bool = False,
    ) -> None:
        safe_message = redact_secrets(message)
        super().__init__(safe_message)
        self.code = code
        self.field = field
        self.hint = hint
        self.retryable = retryable


class LLMClient(Protocol):
    """Protocol implemented by caller-supplied or provider LLM clients."""

    async def complete(
        self,
        prompt: str,
        *,
        system: str | None = None,
        schema: dict[str, Any] | None = None,
        temperature: float = 0.0,
    ) -> Any: ...


@dataclass(frozen=True)
class PromptTemplate:
    """Customizable prompt template for a single extraction pass."""

    system: str
    user: str

    def render(
        self,
        *,
        text: str,
        instructions: str = "",
        section: str | None = None,
        schema_hint: str = "",
    ) -> tuple[str, str]:
        inst_block = f"\nAdditional instructions:\n{instructions.strip()}\n" if instructions.strip() else ""
        sec_block = f"\nSection: {section}\n" if section else ""
        schema_block = f"\nSchema guidance:\n{schema_hint.strip()}\n" if schema_hint.strip() else ""
        rendered_user = self.user.format(
            text=text,
            instructions=inst_block,
            section=sec_block,
            schema_hint=schema_block,
        )
        return self.system, rendered_user


DEFAULT_PROMPTS: dict[str, PromptTemplate] = {
    "entities": PromptTemplate(
        system=(
            "You are a precise knowledge-graph extractor. Extract entities as strict JSON: "
            '{"entities": [{"name": str, "type": str, "aliases": [str], "quote": str, "confidence": float}]}. '
            "Only extract entities explicitly supported by the text."
        ),
        user="{section}{schema_hint}{instructions}\nText:\n{text}",
    ),
    "relations": PromptTemplate(
        system=(
            "You are a precise knowledge-graph extractor. Extract directed relations as strict JSON: "
            '{"relations": [{"from_name": str, "type": str, "to_name": str, "from_type": str, '
            '"to_type": str, "event_time": str|null, "quote": str, "confidence": float}]}. '
            "Use UPPER_SNAKE_CASE for relation types."
        ),
        user="{section}{schema_hint}{instructions}\nText:\n{text}",
    ),
    "preferences": PromptTemplate(
        system=(
            "You are a precise knowledge-graph extractor. Extract user or entity preferences as strict JSON: "
            '{"preferences": [{"subject_name": str, "stance": "prefer"|"avoid", "key": str, '
            '"value": str, "strength": float, "quote": str, "confidence": float}]}.'
        ),
        user="{section}{schema_hint}{instructions}\nText:\n{text}",
    ),
    "decisions": PromptTemplate(
        system=(
            "You are a precise knowledge-graph extractor. Extract decisions as strict JSON: "
            '{"decisions": [{"actor_name": str|null, "title": str, "summary": str, '
            '"status": str, "outcome": str|null, "quote": str, "confidence": float}]}.'
        ),
        user="{section}{schema_hint}{instructions}\nText:\n{text}",
    ),
}

_PASS_SCHEMAS: dict[str, dict[str, Any]] = {
    "entities": {
        "type": "object",
        "properties": {"entities": {"type": "array"}},
        "required": ["entities"],
    },
    "relations": {
        "type": "object",
        "properties": {"relations": {"type": "array"}},
        "required": ["relations"],
    },
    "preferences": {
        "type": "object",
        "properties": {"preferences": {"type": "array"}},
        "required": ["preferences"],
    },
    "decisions": {
        "type": "object",
        "properties": {"decisions": {"type": "array"}},
        "required": ["decisions"],
    },
}


def map_llm_error(exc: Exception) -> LLMExtractionError:
    """Map provider/client exceptions to coded TigerMem LLM errors."""
    if isinstance(exc, LLMExtractionError):
        return exc

    status_code = getattr(exc, "status_code", None) or getattr(exc, "status", None)
    cls_name = type(exc).__name__.lower()
    raw_msg = redact_secrets(str(exc))
    low = raw_msg.lower()

    if status_code == 429 or "ratelimit" in cls_name or "rate limit" in low or "too many requests" in low:
        return LLMExtractionError(
            raw_msg or "LLM provider rate limit exceeded.",
            code="llm_rate_limited",
            hint="Back off and retry the request, or reduce concurrency.",
            retryable=True,
        )

    if (
        status_code in (401, 403)
        or "authentication" in cls_name
        or "permission" in cls_name
        or "invalid api key" in low
        or "unauthorized" in low
        or "forbidden" in low
    ):
        return LLMExtractionError(
            raw_msg or "LLM authentication failed.",
            code="llm_auth_failed",
            hint="Verify your LLM API key and permissions.",
            retryable=False,
        )

    if (
        status_code == 404
        or ("notfound" in cls_name and "model" in low)
        or "model not found" in low
        or "does not exist" in low
    ):
        return LLMExtractionError(
            raw_msg or "Requested LLM model was not found.",
            code="llm_model_not_found",
            field="model",
            hint="Check the configured LLM model identifier.",
            retryable=False,
        )

    return LLMExtractionError(
        raw_msg or f"LLM extraction failed: {type(exc).__name__}",
        code="extraction_failed",
        hint="Inspect provider status and retry if transient.",
        retryable=False,
    )


def _parse_json_payload(raw: Any, pass_name: str) -> dict[str, Any]:
    if isinstance(raw, dict):
        return raw
    if isinstance(raw, str):
        stripped = raw.strip()
        fence = _JSON_FENCE_RE.search(stripped)
        if fence:
            stripped = fence.group(1).strip()
        try:
            parsed = json.loads(stripped)
        except json.JSONDecodeError as exc:
            raise LLMExtractionError(
                f"Malformed JSON returned for '{pass_name}' pass: {exc}",
                code="invalid_llm_output",
                field=pass_name,
                hint="Ensure the LLM returns a valid JSON object matching the pass schema.",
                retryable=True,
            ) from exc
        if not isinstance(parsed, dict):
            raise LLMExtractionError(
                f"Expected JSON object for '{pass_name}' pass, got {type(parsed).__name__}.",
                code="invalid_llm_output",
                field=pass_name,
                hint="Wrap extracted records in a top-level JSON object.",
                retryable=True,
            )
        return parsed
    raise LLMExtractionError(
        f"Unsupported LLM output type for '{pass_name}' pass: {type(raw).__name__}.",
        code="invalid_llm_output",
        field=pass_name,
        hint="Return a dict or JSON string from LLMClient.complete().",
        retryable=True,
    )


def _locate_quote(text: str, quote: str, base_offset: int) -> tuple[int, int]:
    if not quote:
        return base_offset, base_offset
    idx = text.find(quote)
    if idx >= 0:
        return base_offset + idx, base_offset + idx + len(quote)
    return base_offset, base_offset


def _clamp_confidence(value: Any, default: float = 0.8) -> float:
    try:
        num = float(value)
    except (TypeError, ValueError):
        return default
    if not math.isfinite(num):
        return default
    return max(0.0, min(1.0, num))


class LLMExtractor:
    """Structured multi-pass LLM extractor using a caller-supplied LLMClient."""

    tier: str = "llm"

    def __init__(
        self,
        client: LLMClient,
        *,
        instructions: str = "",
        prompts: Mapping[str, PromptTemplate] | None = None,
        temperature: float = 0.0,
    ) -> None:
        self.client = client
        self.instructions = instructions
        self.prompts: dict[str, PromptTemplate] = dict(DEFAULT_PROMPTS)
        if prompts:
            self.prompts.update(prompts)
        self.temperature = temperature

    async def extract(
        self,
        text: str,
        *,
        base_offset: int = 0,
        section: str | None = None,
        schema_hint: str = "",
        passes: Sequence[str] = DEFAULT_PASSES,
    ) -> tuple[ExtractionBundle, int]:
        """Run selected extraction passes.

        Returns ``(bundle, llm_calls)``.
        """
        bundle = ExtractionBundle(tier="llm", dates=extract_dates(text, base_offset=base_offset))
        calls = 0

        for pass_name in passes:
            if pass_name not in self.prompts:
                raise LLMExtractionError(
                    f"Unknown extraction pass: {pass_name!r}.",
                    code="validation_error",
                    field="passes",
                    hint=f"Valid passes are: {', '.join(DEFAULT_PASSES)}.",
                    retryable=False,
                )
            template = self.prompts[pass_name]
            system, user = template.render(
                text=text,
                instructions=self.instructions,
                section=section,
                schema_hint=schema_hint,
            )
            calls += 1
            try:
                raw = await self.client.complete(
                    user,
                    system=system,
                    schema=_PASS_SCHEMAS.get(pass_name),
                    temperature=self.temperature,
                )
            except Exception as exc:
                raise map_llm_error(exc) from exc

            payload = _parse_json_payload(raw, pass_name)
            items = payload.get(pass_name)
            if not isinstance(items, list):
                raise LLMExtractionError(
                    f"Missing or non-list field '{pass_name}' in LLM output.",
                    code="invalid_llm_output",
                    field=pass_name,
                    hint=f"Return JSON containing a '{pass_name}' list.",
                    retryable=True,
                )

            if pass_name == "entities":
                for item in items:
                    if not isinstance(item, dict) or not item.get("name"):
                        raise LLMExtractionError(
                            "Entity item must be an object with a non-empty 'name'.",
                            code="invalid_llm_output",
                            field="entities",
                            retryable=True,
                        )
                    quote = str(item.get("quote") or "")
                    s, e = _locate_quote(text, quote, base_offset)
                    aliases = tuple(str(a) for a in (item.get("aliases") or ()) if a)
                    bundle.entities.append(
                        ExtractedEntity(
                            name=str(item["name"]).strip(),
                            type=str(item.get("type") or "Entity").strip(),
                            aliases=aliases,
                            properties=dict(item.get("properties") or {}),
                            quote=quote,
                            start_offset=s,
                            end_offset=e,
                            confidence=_clamp_confidence(item.get("confidence"), 0.85),
                        )
                    )
            elif pass_name == "relations":
                for item in items:
                    if (
                        not isinstance(item, dict)
                        or not item.get("from_name")
                        or not item.get("type")
                        or not item.get("to_name")
                    ):
                        raise LLMExtractionError(
                            "Relation item must include 'from_name', 'type', and 'to_name'.",
                            code="invalid_llm_output",
                            field="relations",
                            retryable=True,
                        )
                    quote = str(item.get("quote") or "")
                    s, e = _locate_quote(text, quote, base_offset)
                    bundle.relations.append(
                        ExtractedRelation(
                            from_name=str(item["from_name"]).strip(),
                            type=str(item["type"]).strip().upper().replace(" ", "_"),
                            to_name=str(item["to_name"]).strip(),
                            from_type=str(item.get("from_type") or "Entity").strip(),
                            to_type=str(item.get("to_type") or "Entity").strip(),
                            properties=dict(item.get("properties") or {}),
                            event_time=str(item["event_time"]) if item.get("event_time") else None,
                            quote=quote,
                            start_offset=s,
                            end_offset=e,
                            confidence=_clamp_confidence(item.get("confidence"), 0.85),
                        )
                    )
            elif pass_name == "preferences":
                for item in items:
                    if not isinstance(item, dict) or not item.get("subject_name") or not item.get("value"):
                        raise LLMExtractionError(
                            "Preference item must include 'subject_name' and 'value'.",
                            code="invalid_llm_output",
                            field="preferences",
                            retryable=True,
                        )
                    quote = str(item.get("quote") or "")
                    s, e = _locate_quote(text, quote, base_offset)
                    bundle.preferences.append(
                        ExtractedPreference(
                            subject_name=str(item["subject_name"]).strip(),
                            stance=str(item.get("stance") or "prefer").strip().lower(),
                            key=str(item.get("key") or "preference").strip(),
                            value=str(item["value"]).strip(),
                            strength=_clamp_confidence(item.get("strength"), 0.8),
                            quote=quote,
                            start_offset=s,
                            end_offset=e,
                            confidence=_clamp_confidence(item.get("confidence"), 0.85),
                        )
                    )
            elif pass_name == "decisions":
                for item in items:
                    if not isinstance(item, dict) or not item.get("title"):
                        raise LLMExtractionError(
                            "Decision item must include a non-empty 'title'.",
                            code="invalid_llm_output",
                            field="decisions",
                            retryable=True,
                        )
                    quote = str(item.get("quote") or "")
                    s, e = _locate_quote(text, quote, base_offset)
                    actor = str(item["actor_name"]).strip() if item.get("actor_name") else None
                    bundle.decisions.append(
                        ExtractedDecision(
                            actor_name=actor,
                            title=str(item["title"]).strip(),
                            summary=str(item.get("summary") or item["title"]).strip(),
                            status=str(item.get("status") or "accepted").strip(),
                            outcome=str(item["outcome"]).strip() if item.get("outcome") else None,
                            quote=quote,
                            start_offset=s,
                            end_offset=e,
                            confidence=_clamp_confidence(item.get("confidence"), 0.85),
                        )
                    )

        return bundle, calls


async def extract_with_llm(
    text: str,
    client: LLMClient,
    *,
    base_offset: int = 0,
    section: str | None = None,
    instructions: str = "",
    prompts: Mapping[str, PromptTemplate] | None = None,
    schema_hint: str = "",
    passes: Sequence[str] = DEFAULT_PASSES,
) -> tuple[ExtractionBundle, int]:
    """Convenience wrapper for :class:`LLMExtractor`."""
    extractor = LLMExtractor(client, instructions=instructions, prompts=prompts)
    return await extractor.extract(
        text,
        base_offset=base_offset,
        section=section,
        schema_hint=schema_hint,
        passes=passes,
    )
