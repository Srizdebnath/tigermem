"""Typed relations resource."""

from __future__ import annotations

from typing import Any, Mapping, Sequence

from tigermem.resources.common import ResourceBase
from tigermem.schema import ValidationMode


class RelationsResource(ResourceBase):
    """CRUD, bitemporal versioning, correction, ending, and certification for relations."""

    async def get(self, relation_id: str) -> dict[str, Any] | None:
        return await self._ops.get_relation(self._ns, relation_id)

    async def list(
        self,
        *,
        from_id: str | None = None,
        to_id: str | None = None,
        type: str | None = None,
        current_only: bool = True,
        limit: int = 50,
        cursor: str | None = None,
    ) -> dict[str, Any]:
        return await self._ops.list_relations(
            self._ns,
            from_id=from_id,
            to_id=to_id,
            rel_type=type,
            current_only=current_only,
            limit=limit,
            cursor=cursor,
            schema=self.schema,
        )

    async def versions(self, relation_id: str) -> list[dict[str, Any]]:
        return await self._ops.list_relation_versions(self._ns, relation_id)

    async def evidence(self, relation_id: str) -> list[dict[str, Any]]:
        return await self._ops.relation_evidence(self._ns, relation_id)

    async def create(
        self,
        from_entity: str,
        type: str,
        to_entity: str,
        *,
        properties: Mapping[str, Any] | None = None,
        event_time: str | None = None,
        valid_to: str | None = None,
        known_at: str | None = None,
        evidence: Sequence[dict[str, Any]] | None = None,
        certified: Mapping[str, Any] | None = None,
        placeholders: bool = False,
        schema_mode: ValidationMode | None = None,
    ) -> dict[str, Any]:
        return await self._ops.create_relation(
            self._ns,
            from_entity,
            type,
            to_entity,
            properties=properties,
            event_time=event_time,
            valid_to=valid_to,
            known_at=known_at,
            evidence=evidence,
            certified=certified,
            placeholders=placeholders,
            schema=self.schema,
            schema_mode=schema_mode,
        )

    async def update(
        self,
        relation_id: str,
        *,
        properties: Mapping[str, Any] | None = None,
        evidence: Sequence[dict[str, Any]] | None = None,
        event_time: str | None = None,
        valid_to: str | None = None,
        known_at: str | None = None,
        schema_mode: ValidationMode | None = None,
    ) -> dict[str, Any]:
        return await self._ops.update_relation(
            self._ns,
            relation_id,
            properties=properties,
            evidence=evidence,
            event_time=event_time,
            valid_to=valid_to,
            known_at=known_at,
            schema=self.schema,
            schema_mode=schema_mode,
        )

    async def correct(
        self,
        relation_id: str,
        *,
        properties: Mapping[str, Any] | None = None,
        event_time: str | None = None,
        valid_to: str | None = None,
        reason: str | None = None,
        actor: str | None = None,
    ) -> dict[str, Any]:
        return await self._ops.correct_relation(
            self._ns,
            relation_id,
            properties=properties,
            event_time=event_time,
            valid_to=valid_to,
            reason=reason,
            actor=actor,
        )

    async def end(
        self,
        relation_id: str,
        *,
        at: str | None = None,
        reason: str | None = None,
        actor: str | None = None,
    ) -> dict[str, Any]:
        return await self._ops.end_relation(
            self._ns, relation_id, at=at, reason=reason, actor=actor
        )

    async def certify(
        self,
        relation_id: str,
        *,
        by: str | None = None,
        note: str | None = None,
        revoke: bool = False,
    ) -> dict[str, Any]:
        return await self._ops.certify_relation(
            self._ns, relation_id, by=by, note=note, revoke=revoke
        )

    async def delete(self, relation_id: str) -> dict[str, Any]:
        return await self._ops.delete_relation(self._ns, relation_id)


__all__ = ["RelationsResource"]
