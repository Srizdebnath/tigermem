"""Typed decision traces resource."""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from typing import Any

from tigermem.resources.common import ResourceBase


class DecisionsResource(ResourceBase):
    """CRUD operations for structured decision traces."""

    async def get(self, decision_id: str) -> dict[str, Any] | None:
        return await self._ops.get_decision(self._ns, decision_id)

    async def list(
        self,
        *,
        actor: str | None = None,
        status: str | None = None,
        limit: int = 50,
        cursor: str | None = None,
    ) -> dict[str, Any]:
        return await self._ops.list_decisions(self._ns, actor=actor, status=status, limit=limit, cursor=cursor)

    async def create(
        self,
        title: str,
        *,
        actor_entity: str | None = None,
        summary: str | None = None,
        rationale: str | None = None,
        status: str = "decided",
        outcome_entity: str | None = None,
        alternative_entities: Sequence[str] | None = None,
        steps: Sequence[str] | None = None,
        evidence: Sequence[dict[str, Any]] | None = None,
        event_time: str | None = None,
        properties: Mapping[str, Any] | None = None,
    ) -> dict[str, Any]:
        return await self._ops.create_decision(
            self._ns,
            title,
            actor_entity=actor_entity,
            summary=summary,
            rationale=rationale,
            status=status,
            outcome_entity=outcome_entity,
            alternative_entities=alternative_entities,
            steps=steps,
            evidence=evidence,
            event_time=event_time,
            properties=properties,
        )

    async def update(
        self,
        decision_id: str,
        *,
        title: str | None = None,
        summary: str | None = None,
        rationale: str | None = None,
        status: str | None = None,
        outcome_entity: str | None = None,
        alternative_entities: Sequence[str] | None = None,
        steps: Sequence[str] | None = None,
        evidence: Sequence[dict[str, Any]] | None = None,
        properties: Mapping[str, Any] | None = None,
    ) -> dict[str, Any]:
        return await self._ops.update_decision(
            self._ns,
            decision_id,
            title=title,
            summary=summary,
            rationale=rationale,
            status=status,
            outcome_entity=outcome_entity,
            alternative_entities=alternative_entities,
            steps=steps,
            evidence=evidence,
            properties=properties,
        )

    async def delete(self, decision_id: str) -> dict[str, Any]:
        return await self._ops.delete_decision(self._ns, decision_id)


__all__ = ["DecisionsResource"]
