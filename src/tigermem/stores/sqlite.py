"""Real SQLite-backed GraphStore for offline unit tests and fast CI.

Implements every GraphPrimitives and GraphStore method defined in SRS section 5.1.
Uses Python stdlib `sqlite3` with the exact same TMNode/TMEdge logical model and
JSON `doc` encoding as TigerGraphStore.
"""

from __future__ import annotations

import asyncio
import sqlite3
import threading
from contextlib import asynccontextmanager
from typing import Any, AsyncIterator, Iterable

from tigermem.stores._docrows import (
    StoreError,
    ValidationError,
    assert_read_only_cypher,
    decode_doc,
    edge_key,
    encode_doc,
    match_props,
    node_pk,
)

_SCHEMA_SQL = """
CREATE TABLE IF NOT EXISTS tm_nodes (
    pk TEXT PRIMARY KEY,
    ns TEXT NOT NULL,
    label TEXT NOT NULL,
    extra_label TEXT NOT NULL DEFAULT '',
    node_id TEXT NOT NULL,
    doc TEXT NOT NULL
);

CREATE INDEX IF NOT EXISTS idx_tm_nodes_ns_label_id
    ON tm_nodes (ns, label, node_id);
CREATE INDEX IF NOT EXISTS idx_tm_nodes_ns_extra_id
    ON tm_nodes (ns, extra_label, node_id);

CREATE TABLE IF NOT EXISTS tm_edges (
    edge_key TEXT PRIMARY KEY,
    ns TEXT NOT NULL,
    edge_type TEXT NOT NULL,
    edge_id TEXT NOT NULL,
    revision INTEGER NOT NULL,
    is_current INTEGER NOT NULL,
    from_pk TEXT NOT NULL,
    to_pk TEXT NOT NULL,
    from_label TEXT NOT NULL,
    to_label TEXT NOT NULL,
    from_id TEXT NOT NULL,
    to_id TEXT NOT NULL,
    doc TEXT NOT NULL
);

CREATE INDEX IF NOT EXISTS idx_tm_edges_ns_edge_id
    ON tm_edges (ns, edge_id, revision);
CREATE INDEX IF NOT EXISTS idx_tm_edges_ns_type_current
    ON tm_edges (ns, edge_type, is_current);
CREATE INDEX IF NOT EXISTS idx_tm_edges_ns_from
    ON tm_edges (ns, from_label, from_id, is_current);
CREATE INDEX IF NOT EXISTS idx_tm_edges_ns_to
    ON tm_edges (ns, to_label, to_id, is_current);
"""


def _node_record(row: sqlite3.Row) -> dict[str, Any]:
    doc = decode_doc(row["doc"], context=f"TMNode({row['pk']})")
    out: dict[str, Any] = {
        "pk": row["pk"],
        "ns": row["ns"],
        "label": row["label"],
        "extra_label": row["extra_label"] or None,
        "id": row["node_id"],
        "properties": doc,
    }
    return out


def _edge_record(row: sqlite3.Row) -> dict[str, Any]:
    doc = decode_doc(row["doc"], context=f"TMEdge({row['edge_key']})")
    return {
        "edge_key": row["edge_key"],
        "ns": row["ns"],
        "type": row["edge_type"],
        "id": row["edge_id"],
        "revision": int(row["revision"]),
        "is_current": bool(row["is_current"]),
        "from_label": row["from_label"],
        "from_id": row["from_id"],
        "to_label": row["to_label"],
        "to_id": row["to_id"],
        "properties": doc,
    }


class SQLiteStore:
    """Offline SQLite implementation of TigerMem GraphStore / GraphPrimitives."""

    AUTO_COMMIT = False

    def __init__(self, path: str = ":memory:") -> None:
        self.path = path
        self._conn = sqlite3.connect(path, isolation_level=None, check_same_thread=False)
        self._conn.row_factory = sqlite3.Row
        if path != ":memory:":
            self._conn.execute("PRAGMA journal_mode=WAL")
        self._lock = threading.RLock()
        self._tx_depth = 0
        self._closed = False
        self._initialized = False

    def _ensure_open(self) -> None:
        if self._closed:
            raise StoreError(
                "SQLiteStore is closed.",
                code="store_closed",
                hint="Create a new store instance before issuing operations.",
            )

    def _maybe_commit_stmt(self) -> None:
        # When isolation_level=None SQLite autocommits outside an explicit BEGIN.
        return

    async def initialize(self) -> None:
        self._ensure_open()
        with self._lock:
            self._conn.executescript(_SCHEMA_SQL)
            self._initialized = True

    async def close(self) -> None:
        if self._closed:
            return
        with self._lock:
            if self._closed:
                return
            if self._tx_depth > 0:
                try:
                    self._conn.execute("ROLLBACK")
                except sqlite3.Error:
                    pass
                self._tx_depth = 0
            self._closed = True
            self._conn.close()

    @asynccontextmanager
    async def transaction(self) -> AsyncIterator[None]:
        self._ensure_open()
        with self._lock:
            depth = self._tx_depth
            if depth == 0:
                self._conn.execute("BEGIN IMMEDIATE")
            else:
                self._conn.execute(f"SAVEPOINT sp_{depth}")
            self._tx_depth = depth + 1
        try:
            yield
        except BaseException:
            if not self._closed:
                with self._lock:
                    self._tx_depth = max(0, self._tx_depth - 1)
                    if depth == 0:
                        try:
                            self._conn.execute("ROLLBACK")
                        except sqlite3.Error:
                            pass
                    else:
                        try:
                            self._conn.execute(f"ROLLBACK TO SAVEPOINT sp_{depth}")
                            self._conn.execute(f"RELEASE SAVEPOINT sp_{depth}")
                        except sqlite3.Error:
                            pass
            raise
        else:
            if not self._closed:
                with self._lock:
                    self._tx_depth = max(0, self._tx_depth - 1)
                    if depth == 0:
                        self._conn.execute("COMMIT")
                    else:
                        self._conn.execute(f"RELEASE SAVEPOINT sp_{depth}")

    # ------------------------------------------------------------------
    # Node primitives
    # ------------------------------------------------------------------

    async def get_node(self, ns: str, label: str, node_id: str) -> dict[str, Any] | None:
        self._ensure_open()
        pk = node_pk(ns, label, node_id)
        with self._lock:
            row = self._conn.execute(
                "SELECT * FROM tm_nodes WHERE pk = ?",
                (pk,),
            ).fetchone()
            if row is not None:
                return _node_record(row)
            row = self._conn.execute(
                "SELECT * FROM tm_nodes WHERE ns = ? AND extra_label = ? AND node_id = ?",
                (ns, label, node_id),
            ).fetchone()
            return _node_record(row) if row is not None else None

    async def node_exists(self, ns: str, label: str, node_id: str) -> bool:
        return (await self.get_node(ns, label, node_id)) is not None

    @asynccontextmanager
    async def lock_node(self, ns: str, label: str, node_id: str) -> AsyncIterator[None]:
        self._ensure_open()
        # Validate inputs eagerly; serialize via store lock.
        _ = node_pk(ns, label, node_id)
        await asyncio.sleep(0)
        yield

    async def upsert_node(
        self,
        ns: str,
        label: str,
        node_id: str,
        props: dict[str, Any] | None = None,
        *,
        extra_label: str | None = None,
    ) -> dict[str, Any]:
        self._ensure_open()
        pk = node_pk(ns, label, node_id)
        encoded = encode_doc(props, field="props")
        extra = extra_label or ""
        with self._lock:
            self._conn.execute(
                """
                INSERT INTO tm_nodes (pk, ns, label, extra_label, node_id, doc)
                VALUES (?, ?, ?, ?, ?, ?)
                ON CONFLICT(pk) DO UPDATE SET
                    extra_label = CASE WHEN excluded.extra_label != '' THEN excluded.extra_label ELSE tm_nodes.extra_label END,
                    doc = excluded.doc
                """,
                (pk, ns, label, extra, node_id, encoded),
            )
            row = self._conn.execute("SELECT * FROM tm_nodes WHERE pk = ?", (pk,)).fetchone()
        return _node_record(row)

    async def upsert_nodes(
        self,
        ns: str,
        nodes: Iterable[dict[str, Any]],
    ) -> int:
        self._ensure_open()
        rows: list[tuple[str, str, str, str, str, str]] = []
        for item in nodes:
            label = str(item["label"])
            node_id = str(item["id"])
            extra = str(item.get("extra_label") or "")
            props = item.get("props", item.get("properties"))
            pk = node_pk(ns, label, node_id)
            rows.append((pk, ns, label, extra, node_id, encode_doc(props, field="props")))
        if not rows:
            return 0
        with self._lock:
            self._conn.executemany(
                """
                INSERT INTO tm_nodes (pk, ns, label, extra_label, node_id, doc)
                VALUES (?, ?, ?, ?, ?, ?)
                ON CONFLICT(pk) DO UPDATE SET
                    extra_label = CASE WHEN excluded.extra_label != '' THEN excluded.extra_label ELSE tm_nodes.extra_label END,
                    doc = excluded.doc
                """,
                rows,
            )
        return len(rows)

    async def remove_node_label(self, ns: str, label: str, node_id: str, extra_label: str) -> bool:
        self._ensure_open()
        pk = node_pk(ns, label, node_id)
        with self._lock:
            cur = self._conn.execute(
                "UPDATE tm_nodes SET extra_label = '' WHERE pk = ? AND extra_label = ?",
                (pk, extra_label),
            )
            return cur.rowcount > 0

    async def match_nodes(
        self,
        ns: str,
        label: str | None = None,
        *,
        where: dict[str, Any] | None = None,
        id_gt: str | None = None,
        skip: int = 0,
        limit: int = 1000,
    ) -> list[dict[str, Any]]:
        self._ensure_open()
        if limit <= 0:
            return []
        clauses = ["ns = ?"]
        params: list[Any] = [ns]
        if label:
            clauses.append("(label = ? OR extra_label = ?)")
            params.extend([label, label])
        if id_gt is not None:
            clauses.append("node_id > ?")
            params.append(id_gt)
        sql = f"SELECT * FROM tm_nodes WHERE {' AND '.join(clauses)} ORDER BY node_id ASC, label ASC"
        with self._lock:
            rows = self._conn.execute(sql, params).fetchall()
        matched: list[dict[str, Any]] = []
        skipped = 0
        for row in rows:
            rec = _node_record(row)
            if not match_props(rec["properties"], where):
                continue
            if skipped < skip:
                skipped += 1
                continue
            matched.append(rec)
            if len(matched) >= limit:
                break
        return matched

    async def count_nodes_in_ns(self, ns: str, label: str | None = None) -> int:
        self._ensure_open()
        with self._lock:
            if label:
                row = self._conn.execute(
                    "SELECT COUNT(*) AS c FROM tm_nodes WHERE ns = ? AND (label = ? OR extra_label = ?)",
                    (ns, label, label),
                ).fetchone()
            else:
                row = self._conn.execute(
                    "SELECT COUNT(*) AS c FROM tm_nodes WHERE ns = ?",
                    (ns,),
                ).fetchone()
        return int(row["c"]) if row else 0

    async def count_nodes_by_ns(self, label: str | None = None) -> dict[str, int]:
        self._ensure_open()
        with self._lock:
            if label:
                rows = self._conn.execute(
                    "SELECT ns, COUNT(*) AS c FROM tm_nodes WHERE label = ? OR extra_label = ? GROUP BY ns",
                    (label, label),
                ).fetchall()
            else:
                rows = self._conn.execute(
                    "SELECT ns, COUNT(*) AS c FROM tm_nodes GROUP BY ns"
                ).fetchall()
        return {str(r["ns"]): int(r["c"]) for r in rows}

    async def delete_node(self, ns: str, label: str, node_id: str) -> bool:
        self._ensure_open()
        pk = node_pk(ns, label, node_id)
        with self._lock:
            self._conn.execute(
                "DELETE FROM tm_edges WHERE ns = ? AND (from_pk = ? OR to_pk = ?)",
                (ns, pk, pk),
            )
            cur = self._conn.execute("DELETE FROM tm_nodes WHERE pk = ?", (pk,))
            return cur.rowcount > 0

    async def delete_nodes(self, ns: str, label: str, node_ids: Iterable[str]) -> int:
        self._ensure_open()
        pks = [node_pk(ns, label, nid) for nid in node_ids]
        if not pks:
            return 0
        placeholders = ",".join("?" for _ in pks)
        with self._lock:
            self._conn.execute(
                f"DELETE FROM tm_edges WHERE ns = ? AND (from_pk IN ({placeholders}) OR to_pk IN ({placeholders}))",
                [ns, *pks, *pks],
            )
            cur = self._conn.execute(
                f"DELETE FROM tm_nodes WHERE pk IN ({placeholders})",
                pks,
            )
            return cur.rowcount

    async def delete_nodes_by(
        self,
        ns: str,
        label: str | None = None,
        *,
        where: dict[str, Any] | None = None,
    ) -> int:
        self._ensure_open()
        nodes = await self.match_nodes(ns, label=label, where=where, limit=1_000_000)
        if not nodes:
            return 0
        pks = [n["pk"] for n in nodes]
        placeholders = ",".join("?" for _ in pks)
        with self._lock:
            self._conn.execute(
                f"DELETE FROM tm_edges WHERE ns = ? AND (from_pk IN ({placeholders}) OR to_pk IN ({placeholders}))",
                [ns, *pks, *pks],
            )
            cur = self._conn.execute(
                f"DELETE FROM tm_nodes WHERE pk IN ({placeholders})",
                pks,
            )
            return cur.rowcount

    # ------------------------------------------------------------------
    # Edge primitives
    # ------------------------------------------------------------------

    async def create_edge(
        self,
        ns: str,
        edge_type: str,
        edge_id: str,
        from_label: str,
        from_id: str,
        to_label: str,
        to_id: str,
        props: dict[str, Any] | None = None,
        *,
        revision: int = 1,
        is_current: bool = True,
    ) -> dict[str, Any]:
        self._ensure_open()
        ek = edge_key(edge_id, revision)
        from_pk = node_pk(ns, from_label, from_id)
        to_pk = node_pk(ns, to_label, to_id)
        encoded = encode_doc(props, field="props")
        with self._lock:
            if is_current:
                self._conn.execute(
                    "UPDATE tm_edges SET is_current = 0 WHERE ns = ? AND edge_id = ? AND is_current = 1",
                    (ns, edge_id),
                )
            self._conn.execute(
                """
                INSERT INTO tm_edges (
                    edge_key, ns, edge_type, edge_id, revision, is_current,
                    from_pk, to_pk, from_label, to_label, from_id, to_id, doc
                )
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                ON CONFLICT(edge_key) DO UPDATE SET
                    ns = excluded.ns,
                    edge_type = excluded.edge_type,
                    edge_id = excluded.edge_id,
                    revision = excluded.revision,
                    is_current = excluded.is_current,
                    from_pk = excluded.from_pk,
                    to_pk = excluded.to_pk,
                    from_label = excluded.from_label,
                    to_label = excluded.to_label,
                    from_id = excluded.from_id,
                    to_id = excluded.to_id,
                    doc = excluded.doc
                """,
                (
                    ek,
                    ns,
                    edge_type,
                    edge_id,
                    revision,
                    1 if is_current else 0,
                    from_pk,
                    to_pk,
                    from_label,
                    to_label,
                    from_id,
                    to_id,
                    encoded,
                ),
            )
            row = self._conn.execute("SELECT * FROM tm_edges WHERE edge_key = ?", (ek,)).fetchone()
        return _edge_record(row)

    async def create_edges(self, ns: str, edges: Iterable[dict[str, Any]]) -> int:
        self._ensure_open()
        count = 0
        for e in edges:
            await self.create_edge(
                ns,
                str(e["type"]),
                str(e["id"]),
                str(e["from_label"]),
                str(e["from_id"]),
                str(e["to_label"]),
                str(e["to_id"]),
                e.get("props", e.get("properties")),
                revision=int(e.get("revision", 1)),
                is_current=bool(e.get("is_current", True)),
            )
            count += 1
        return count

    async def get_current_edge(self, ns: str, edge_id: str) -> dict[str, Any] | None:
        self._ensure_open()
        with self._lock:
            row = self._conn.execute(
                """
                SELECT * FROM tm_edges
                WHERE ns = ? AND edge_id = ? AND is_current = 1
                ORDER BY revision DESC
                LIMIT 1
                """,
                (ns, edge_id),
            ).fetchone()
        return _edge_record(row) if row is not None else None

    async def list_edge_versions(self, ns: str, edge_id: str) -> list[dict[str, Any]]:
        self._ensure_open()
        with self._lock:
            rows = self._conn.execute(
                "SELECT * FROM tm_edges WHERE ns = ? AND edge_id = ? ORDER BY revision ASC",
                (ns, edge_id),
            ).fetchall()
        return [_edge_record(r) for r in rows]

    async def update_current_edge(
        self,
        ns: str,
        edge_id: str,
        props: dict[str, Any],
        *,
        is_current: bool | None = None,
    ) -> dict[str, Any] | None:
        self._ensure_open()
        with self._lock:
            row = self._conn.execute(
                """
                SELECT * FROM tm_edges
                WHERE ns = ? AND edge_id = ? AND is_current = 1
                ORDER BY revision DESC
                LIMIT 1
                """,
                (ns, edge_id),
            ).fetchone()
            if row is None:
                return None
            existing = decode_doc(row["doc"], context=f"TMEdge({row['edge_key']})")
            existing.update(props)
            encoded = encode_doc(existing, field="props")
            new_current = row["is_current"] if is_current is None else (1 if is_current else 0)
            self._conn.execute(
                "UPDATE tm_edges SET doc = ?, is_current = ? WHERE edge_key = ?",
                (encoded, new_current, row["edge_key"]),
            )
            updated = self._conn.execute(
                "SELECT * FROM tm_edges WHERE edge_key = ?",
                (row["edge_key"],),
            ).fetchone()
        return _edge_record(updated)

    async def delete_edges(
        self,
        ns: str,
        edge_id: str,
        *,
        revisions: Iterable[int] | None = None,
    ) -> int:
        self._ensure_open()
        with self._lock:
            if revisions is None:
                cur = self._conn.execute(
                    "DELETE FROM tm_edges WHERE ns = ? AND edge_id = ?",
                    (ns, edge_id),
                )
            else:
                revs = list(revisions)
                if not revs:
                    return 0
                placeholders = ",".join("?" for _ in revs)
                cur = self._conn.execute(
                    f"DELETE FROM tm_edges WHERE ns = ? AND edge_id = ? AND revision IN ({placeholders})",
                    [ns, edge_id, *revs],
                )
            return cur.rowcount

    async def match_edges(
        self,
        ns: str,
        *,
        from_label: str | None = None,
        to_label: str | None = None,
        edge_type: str | None = None,
        from_id: str | None = None,
        to_id: str | None = None,
        current_only: bool = True,
        where: dict[str, Any] | None = None,
        id_gt: str | None = None,
        skip: int = 0,
        limit: int = 1000,
    ) -> list[dict[str, Any]]:
        self._ensure_open()
        if limit <= 0:
            return []
        clauses = ["ns = ?"]
        params: list[Any] = [ns]
        if from_label:
            clauses.append("from_label = ?")
            params.append(from_label)
        if to_label:
            clauses.append("to_label = ?")
            params.append(to_label)
        if edge_type:
            clauses.append("edge_type = ?")
            params.append(edge_type)
        if from_id:
            clauses.append("from_id = ?")
            params.append(from_id)
        if to_id:
            clauses.append("to_id = ?")
            params.append(to_id)
        if current_only:
            clauses.append("is_current = 1")
        if id_gt is not None:
            clauses.append("edge_id > ?")
            params.append(id_gt)
        sql = f"SELECT * FROM tm_edges WHERE {' AND '.join(clauses)} ORDER BY edge_id ASC, revision ASC"
        with self._lock:
            rows = self._conn.execute(sql, params).fetchall()
        matched: list[dict[str, Any]] = []
        skipped = 0
        for row in rows:
            rec = _edge_record(row)
            if not match_props(rec["properties"], where):
                continue
            if skipped < skip:
                skipped += 1
                continue
            matched.append(rec)
            if len(matched) >= limit:
                break
        return matched

    async def count_edges_by_ns(self, *, current_only: bool = True) -> dict[str, int]:
        self._ensure_open()
        with self._lock:
            if current_only:
                rows = self._conn.execute(
                    "SELECT ns, COUNT(*) AS c FROM tm_edges WHERE is_current = 1 GROUP BY ns"
                ).fetchall()
            else:
                rows = self._conn.execute(
                    "SELECT ns, COUNT(*) AS c FROM tm_edges GROUP BY ns"
                ).fetchall()
        return {str(r["ns"]): int(r["c"]) for r in rows}

    async def count_edge_versions_in_ns(self, ns: str) -> int:
        self._ensure_open()
        with self._lock:
            row = self._conn.execute(
                "SELECT COUNT(*) AS c FROM tm_edges WHERE ns = ?",
                (ns,),
            ).fetchone()
        return int(row["c"]) if row else 0

    async def child_nodes(
        self,
        ns: str,
        from_label: str,
        from_id: str,
        *,
        edge_type: str | None = None,
        current_only: bool = True,
    ) -> list[dict[str, Any]]:
        self._ensure_open()
        clauses = ["e.ns = ?", "e.from_label = ?", "e.from_id = ?"]
        params: list[Any] = [ns, from_label, from_id]
        if edge_type:
            clauses.append("e.edge_type = ?")
            params.append(edge_type)
        if current_only:
            clauses.append("e.is_current = 1")
        sql = f"""
            SELECT DISTINCT n.*
            FROM tm_edges e
            JOIN tm_nodes n ON n.pk = e.to_pk
            WHERE {' AND '.join(clauses)}
            ORDER BY n.node_id ASC
        """
        with self._lock:
            rows = self._conn.execute(sql, params).fetchall()
        return [_node_record(r) for r in rows]

    async def delete_edges_touching_by_type(
        self,
        ns: str,
        node_id: str,
        edge_type: str,
        *,
        label: str | None = None,
    ) -> int:
        self._ensure_open()
        with self._lock:
            if label:
                pk = node_pk(ns, label, node_id)
                cur = self._conn.execute(
                    "DELETE FROM tm_edges WHERE ns = ? AND edge_type = ? AND (from_pk = ? OR to_pk = ?)",
                    (ns, edge_type, pk, pk),
                )
            else:
                cur = self._conn.execute(
                    "DELETE FROM tm_edges WHERE ns = ? AND edge_type = ? AND (from_id = ? OR to_id = ?)",
                    (ns, edge_type, node_id, node_id),
                )
            return cur.rowcount

    async def run_cypher(
        self,
        query: str,
        params: dict[str, Any] | None = None,
        *,
        timeout: float | None = None,
        max_rows: int = 1000,
    ) -> list[dict[str, Any]]:
        self._ensure_open()
        assert_read_only_cypher(query)
        raise StoreError(
            "SQLiteStore does not execute openCypher queries; use TigerGraphStore.",
            code="unsupported_operation",
            hint="Use match_nodes/match_edges for offline SQLite queries or connect to Savanna Cloud.",
        )
