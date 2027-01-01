"""Typed preferences resource."""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from typing import Any

from tigermem.resources.common import ResourceBase


class PreferencesResource(ResourceBase):
    """CRUD and versioning for user/agent preferences."""

    async def get(self, preference_id: str) -> dict[str, Any] | None:
        return await self._ops.get_preference(self._ns, preference_id)

    async def list(
        self,
        *,
        subject: str | None = None,
        key: str | None = None,
        stance: str | None = None,
        current_only: bool = True,
        limit: int = 50,
        cursor: str | None = None,
    ) -> dict[str, Any]:
        return await self._ops.list_preferences(
            self._ns,
            subject=subject,
            key=key,
            stance=stance,
            current_only=current_only,
            limit=limit,
            cursor=cursor,
        )

    async def versions(self, preference_id: str) -> list[dict[str, Any]]:
        return await self._ops.list_preference_versions(self._ns, preference_id)

    async def create(
        self,
        subject_entity: str,
        stance: str,
        key: str,
        value_entity: str,
        *,
        strength: float = 1.0,
        properties: Mapping[str, Any] | None = None,
        evidence: Sequence[dict[str, Any]] | None = None,
        event_time: str | None = None,
        known_at: str | None = None,
        placeholders: bool = False,
    ) -> dict[str, Any]:
        return await self._ops.create_preference(
            self._ns,
            subject_entity,
            stance,
            key,
            value_entity,
            strength=strength,
            properties=properties,
            evidence=evidence,
            event_time=event_time,
            known_at=known_at,
            placeholders=placeholders,
        )

    async def update(
        self,
        preference_id: str,
        *,
        stance: str | None = None,
        strength: float | None = None,
        value_entity: str | None = None,
        properties: Mapping[str, Any] | None = None,
        evidence: Sequence[dict[str, Any]] | None = None,
        event_time: str | None = None,
    ) -> dict[str, Any]:
        return await self._ops.update_preference(
            self._ns,
            preference_id,
            stance=stance,
            strength=strength,
            value_entity=value_entity,
            properties=properties,
            evidence=evidence,
            event_time=event_time,
        )

    async def delete(self, preference_id: str) -> dict[str, Any]:
        return await self._ops.delete_preference(self._ns, preference_id)


__all__ = ["PreferencesResource"]
