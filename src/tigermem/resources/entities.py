"""Typed entities resource."""

from __future__ import annotations

from typing import Any, Mapping, Sequence

from tigermem.resources.common import ResourceBase
from tigermem.schema import ValidationMode


class EntitiesResource(ResourceBase):
    """CRUD, search, retype, evidence, and reversible merge/unmerge for entities."""

    async def get(self, entity_id: str) -> dict[str, Any] | None:
        return await self._ops.get_entity(self._ns, entity_id)

    async def list(
        self,
        *,
        type: str | None = None,
        include_placeholders: bool = True,
        limit: int = 50,
        cursor: str | None = None,
    ) -> dict[str, Any]:
        return await self._ops.list_entities(
            self._ns,
            entity_type=type,
            include_placeholders=include_placeholders,
            limit=limit,
            cursor=cursor,
            schema=self.schema,
        )

    async def find(
        self,
        query: str,
        *,
        type: str | None = None,
        fuzzy: bool = False,
        threshold: float = 0.6,
        limit: int = 20,
    ) -> list[dict[str, Any]]:
        return await self._ops.find_entities(
            self._ns,
            query,
            entity_type=type,
            fuzzy=fuzzy,
            threshold=threshold,
            limit=limit,
            schema=self.schema,
        )

    async def create(
        self,
        type: str,
        name: str,
        *,
        aliases: Sequence[str] | None = None,
        external_ids: Mapping[str, str] | None = None,
        properties: Mapping[str, Any] | None = None,
        placeholder: bool = False,
        schema_mode: ValidationMode | None = None,
    ) -> dict[str, Any]:
        return await self._ops.upsert_entity(
            self._ns,
            type,
            name,
            aliases=aliases,
            external_ids=external_ids,
            properties=properties,
            placeholder=placeholder,
            schema=self.schema,
            schema_mode=schema_mode,
        )

    async def update(
        self,
        entity_id: str,
        *,
        name: str | None = None,
        aliases: Sequence[str] | None = None,
        external_ids: Mapping[str, str] | None = None,
        properties: Mapping[str, Any] | None = None,
        placeholder: bool | None = None,
        schema_mode: ValidationMode | None = None,
    ) -> dict[str, Any]:
        return await self._ops.update_entity(
            self._ns,
            entity_id,
            name=name,
            aliases=aliases,
            external_ids=external_ids,
            properties=properties,
            placeholder=placeholder,
            schema=self.schema,
            schema_mode=schema_mode,
        )

    async def retype(
        self,
        entity_id: str,
        new_type: str,
        *,
        schema_mode: ValidationMode | None = None,
    ) -> dict[str, Any]:
        return await self._ops.retype_entity(
            self._ns,
            entity_id,
            new_type,
            schema=self.schema,
            schema_mode=schema_mode,
        )

    async def delete(self, entity_id: str) -> dict[str, Any]:
        return await self._ops.delete_entity(self._ns, entity_id)

    async def evidence(self, entity_id: str) -> list[dict[str, Any]]:
        return await self._ops.entity_evidence(self._ns, entity_id)

    async def merges(
        self,
        *,
        entity_id: str | None = None,
        limit: int = 50,
        cursor: str | None = None,
    ) -> dict[str, Any]:
        return await self._ops.list_merges(
            self._ns, entity_id=entity_id, limit=limit, cursor=cursor
        )

    async def merge(
        self,
        survivor_id: str,
        absorbed_id: str,
        *,
        actor: str | None = None,
        note: str | None = None,
    ) -> dict[str, Any]:
        return await self._ops.merge_entities(
            self._ns, survivor_id, absorbed_id, actor=actor, note=note
        )

    async def unmerge(self, merge_id: str) -> dict[str, Any]:
        return await self._ops.unmerge(self._ns, merge_id)


__all__ = ["EntitiesResource"]
