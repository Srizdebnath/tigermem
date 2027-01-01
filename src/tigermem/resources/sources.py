"""Typed sources resource."""

from __future__ import annotations

from typing import Any

from tigermem.resources.common import ResourceBase


class SourcesResource(ResourceBase):
    """List sources, inspect versions, diff versions, and retire/erase sources."""

    async def list(self, *, limit: int = 50, cursor: str | None = None) -> dict[str, Any]:
        return await self._ops.list_sources(self._ns, limit=limit, cursor=cursor)

    async def versions(self, source_id: str) -> list[dict[str, Any]]:
        return await self._ops.list_source_versions(self._ns, source_id)

    async def diff(self, old_version_id: str, new_version_id: str) -> dict[str, list[str]]:
        return await self._ops.compute_source_diff(self._ns, old_version_id, new_version_id)

    async def forget(
        self,
        source_id: str,
        *,
        mode: str = "retire",
        dry_run: bool = False,
    ) -> dict[str, Any]:
        return await self._ops.forget_source(self._ns, source_id, mode=mode, dry_run=dry_run)


__all__ = ["SourcesResource"]
