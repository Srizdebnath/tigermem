"""Typed maintenance resource."""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from typing import Any

from tigermem.resources.common import ResourceBase


class MaintenanceResource(ResourceBase):
    """Graph hygiene, decay, pruning, deduplication, migrations, and diagnostics."""

    async def decay(
        self,
        *,
        half_life_days: float = 30.0,
        now: str | None = None,
        min_score: float = 0.0,
        dry_run: bool = False,
    ) -> dict[str, Any]:
        return await self._ops.decay(
            self._ns,
            half_life_days=half_life_days,
            now=now,
            min_score=min_score,
            dry_run=dry_run,
        )

    async def prune(
        self,
        *,
        older_than: str | None = None,
        min_relevance: float | None = None,
        orphaned: bool = False,
        max_delete: int = 100,
        dry_run: bool = False,
    ) -> dict[str, Any]:
        return await self._ops.prune(
            self._ns,
            older_than=older_than,
            min_relevance=min_relevance,
            orphaned=orphaned,
            max_delete=max_delete,
            dry_run=dry_run,
        )

    async def duplicate_entities(
        self,
        *,
        type: str | None = None,
        threshold: float = 0.82,
        max_comparisons: int = 5000,
    ) -> list[dict[str, Any]]:
        return await self._ops.duplicate_entities(
            self._ns,
            entity_type=type,
            threshold=threshold,
            max_comparisons=max_comparisons,
        )

    async def dedupe(
        self,
        *,
        type: str | None = None,
        threshold: float = 0.92,
        dry_run: bool = False,
        actor: str = "maintenance:dedupe",
    ) -> dict[str, Any]:
        return await self._ops.dedupe(
            self._ns,
            entity_type=type,
            threshold=threshold,
            dry_run=dry_run,
            actor=actor,
        )

    async def rename_type(
        self,
        kind: str,
        old_type: str,
        new_type: str,
    ) -> dict[str, Any]:
        return await self._ops.rename_type(self._ns, kind, old_type, new_type)

    async def migrate_attributes(
        self,
        *,
        entity_type: str | None = None,
        rename: Mapping[str, str] | None = None,
        drop: Sequence[str] | None = None,
        defaults: Mapping[str, Any] | None = None,
        dry_run: bool = False,
    ) -> dict[str, Any]:
        return await self._ops.migrate_attributes(
            self._ns,
            entity_type=entity_type,
            rename=rename,
            drop=drop,
            defaults=defaults,
            dry_run=dry_run,
        )

    async def doctor(self) -> dict[str, Any]:
        return await self._ops.doctor(self._ns)


__all__ = ["MaintenanceResource"]
