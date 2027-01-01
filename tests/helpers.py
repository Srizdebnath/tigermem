"""Shared test helpers for TigerMem Phase 2 tests."""

from __future__ import annotations

import os
from typing import Any

from tigermem.stores.sqlite import SQLiteStore
from tigermem.stores.tigergraph import TigerGraphStore
from tigermem.testing import unique_ns

__all__ = ["make_sqlite_store", "make_live_tg_store_if_configured", "unique_ns"]


async def make_sqlite_store(path: str = ":memory:") -> SQLiteStore:
    """Create and initialize a real offline SQLiteStore."""
    store = SQLiteStore(path)
    await store.initialize()
    return store


async def make_live_tg_store_if_configured() -> TigerGraphStore | None:
    """Return an initialized TigerGraphStore when Savanna Cloud env vars are set."""
    host = os.environ.get("TIGERMEM_TG_HOST", "").strip()
    if not host:
        return None
    graph = os.environ.get("TIGERMEM_TG_GRAPH", "tigermem").strip() or "tigermem"
    token = os.environ.get("TIGERMEM_TG_TOKEN") or None
    secret = os.environ.get("TIGERMEM_TG_SECRET") or None
    port_raw = os.environ.get("TIGERMEM_TG_PORT", "").strip()
    port = int(port_raw) if port_raw else None
    kwargs: dict[str, Any] = {
        "host": host,
        "graph": graph,
        "token": token,
        "secret": secret,
        "port": port,
    }
    store = TigerGraphStore(**kwargs)
    await store.initialize()
    return store
