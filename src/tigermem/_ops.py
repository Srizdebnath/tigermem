"""Backend-agnostic core graph operations engine for TigerMem.

All business logic—deterministic ID derivation, alias merging, external ID
conflict detection, bitemporal relation versioning, preference versioning,
decision trace validation, source/version/chunk/evidence linking, source_diff,
entity merge/unmerge with ``MergeRecord``, and maintenance—lives here.

This module calls ONLY ``GraphPrimitives`` methods so it runs identically
over ``SQLiteStore``, ``TigerGraphStore``, or any conformant store.
"""

from __future__ import annotations

import hashlib
import math
from collections.abc import Mapping, Sequence
from datetime import datetime, timezone
from typing import Any

from tigermem.errors import ConflictError, NotFoundError, ValidationError
from tigermem.ids import chunk_id as make_chunk_id
from tigermem.ids import decision_id as make_decision_id
from tigermem.ids import entity_id as make_entity_id
from tigermem.ids import evidence_id as make_evidence_id
from tigermem.ids import (
    normalize_rel_type,
    normalize_source_text,
)
from tigermem.ids import preference_id as make_preference_id
from tigermem.ids import relation_id as make_relation_id
from tigermem.ids import source_node_id as make_source_node_id
from tigermem.protocols import GraphPrimitives
from tigermem.schema import Schema, SchemaViolation, ValidationMode
from tigermem.terms import normalize_term, similarity

# Node labels stored in TMNode / tm_nodes
LABEL_ENTITY = "Entity"
LABEL_PREFERENCE = "Preference"
LABEL_DECISION = "Decision"
LABEL_SOURCE = "Source"
LABEL_SOURCE_VERSION = "SourceVersion"
LABEL_CHUNK = "Chunk"
LABEL_EVIDENCE = "Evidence"
LABEL_MERGE = "MergeRecord"

# Structural edge types stored in TMEdge / tm_edges
EDGE_HAS_VERSION = "HAS_VERSION"
EDGE_HAS_CHUNK = "HAS_CHUNK"
EDGE_FROM_CHUNK = "FROM_CHUNK"
EDGE_SUPPORTS = "SUPPORTS"
EDGE_PREFERENCE = "HAS_PREFERENCE"
EDGE_DECIDED_BY = "DECIDED_BY"
EDGE_OUTCOME = "OUTCOME"
EDGE_ALTERNATIVE = "ALTERNATIVE"

_STRUCTURAL_EDGE_TYPES: frozenset[str] = frozenset(
    {
        EDGE_HAS_VERSION,
        EDGE_HAS_CHUNK,
        EDGE_FROM_CHUNK,
        EDGE_SUPPORTS,
        EDGE_PREFERENCE,
        EDGE_DECIDED_BY,
        EDGE_OUTCOME,
        EDGE_ALTERNATIVE,
    }
)


def _utc_now() -> str:
    return datetime.now(timezone.utc).isoformat().replace("+00:00", "Z")


def _parse_dt(value: str | None) -> datetime | None:
    if not value:
        return None
    try:
        dt = datetime.fromisoformat(value.replace("Z", "+00:00"))
        if dt.tzinfo is None:
            dt = dt.replace(tzinfo=timezone.utc)
        return dt
    except ValueError:
        return None


def _short_hash(*parts: str) -> str:
    h = hashlib.blake2b(digest_size=12)
    for part in parts:
        encoded = part.encode("utf-8")
        h.update(len(encoded).to_bytes(4, "big"))
        h.update(encoded)
    return h.hexdigest()


def _dedupe_strs(values: Sequence[str] | None) -> list[str]:
    if not values:
        return []
    out: list[str] = []
    seen: set[str] = set()
    for v in values:
        if not isinstance(v, str):
            continue
        s = v.strip()
        if not s:
            continue
        key = normalize_term(s)
        if key not in seen:
            seen.add(key)
            out.append(s)
    return out


def _paginate_list(items: list[dict[str, Any]], *, limit: int = 50, cursor: str | None = None) -> dict[str, Any]:
    if limit < 1:
        raise ValidationError("limit must be >= 1", code="invalid_input", field="limit")
    start = 0
    if cursor is not None:
        try:
            start = max(0, int(cursor))
        except ValueError:
            raise ValidationError(
                f"Invalid pagination cursor '{cursor}'",
                code="invalid_input",
                field="cursor",
            ) from None
    page_items = items[start : start + limit]
    next_idx = start + limit
    next_cursor = str(next_idx) if next_idx < len(items) else None
    return {
        "items": page_items,
        "next_cursor": next_cursor,
        "total": len(items),
    }


def _merge_external_ids(
    existing: Mapping[str, str],
    incoming: Mapping[str, str],
    *,
    entity_id: str,
) -> dict[str, str]:
    merged = dict(existing)
    for k, v in incoming.items():
        if v is None:
            continue
        sv = str(v)
        if k in merged and merged[k] != sv:
            raise ConflictError(
                "entity",
                entity_id,
                f"External ID conflict on entity '{entity_id}' for key '{k}': "
                f"existing='{merged[k]}' vs incoming='{sv}'",
                code="external_id_conflict",
                field="external_ids",
                hint="Verify entity identity or merge entities explicitly after reconciling external IDs.",
            )
        merged[k] = sv
    return merged


def _edge_props(row: Mapping[str, Any]) -> Mapping[str, Any]:
    raw_props = row.get("props")
    if isinstance(raw_props, Mapping):
        return raw_props
    raw_properties = row.get("properties")
    if isinstance(raw_properties, Mapping):
        return raw_properties
    return row


def _edge_to_relation(row: Mapping[str, Any]) -> dict[str, Any]:
    """Hydrate a GraphPrimitives edge row into a Relation dict."""
    props = _edge_props(row)
    edge_id = str(row.get("edge_id") or row.get("id") or props.get("id") or "")
    from_id = str(row.get("from_id") or props.get("from_entity") or "")
    to_id = str(row.get("to_id") or props.get("to_entity") or "")
    rel_type = str(row.get("type") or row.get("edge_type") or props.get("type") or "")
    rev_value = row.get("revision") if row.get("revision") is not None else props.get("revision")
    revision = int(rev_value) if rev_value is not None else 1
    is_current = bool(row.get("is_current") if row.get("is_current") is not None else props.get("is_current", True))
    return {
        "id": edge_id,
        "from_entity": from_id,
        "type": rel_type,
        "to_entity": to_id,
        "properties": dict(props.get("properties") or {}),
        "evidence": list(props.get("evidence") or []),
        "event_time": props.get("event_time"),
        "valid_to": props.get("valid_to"),
        "known_at": props.get("known_at"),
        "revision": revision,
        "is_current": is_current,
        "invalidated_by": props.get("invalidated_by"),
        "certified": props.get("certified"),
        "corrections": list(props.get("corrections") or []),
        "relevance": float(props.get("relevance", 1.0)),
    }


def _edge_to_preference_version(row: Mapping[str, Any]) -> dict[str, Any]:
    props = _edge_props(row)
    rev_value = row.get("revision") if row.get("revision") is not None else props.get("revision")
    return {
        "id": str(row.get("edge_id") or row.get("id") or props.get("id") or ""),
        "subject_entity": str(row.get("from_id") or props.get("subject_entity") or ""),
        "stance": props.get("stance"),
        "key": props.get("key"),
        "value_entity": props.get("value_entity"),
        "strength": float(props.get("strength", 1.0)),
        "properties": dict(props.get("properties") or {}),
        "evidence": list(props.get("evidence") or []),
        "event_time": props.get("event_time"),
        "valid_to": props.get("valid_to"),
        "known_at": props.get("known_at"),
        "revision": int(rev_value) if rev_value is not None else 1,
        "is_current": bool(
            row.get("is_current") if row.get("is_current") is not None else props.get("is_current", True)
        ),
        "invalidated_by": props.get("invalidated_by"),
    }


class GraphOps:
    """Backend-agnostic core operations executed against a ``GraphPrimitives`` store."""

    def __init__(self, store: GraphPrimitives) -> None:
        self._store = store

    @property
    def store(self) -> GraphPrimitives:
        return self._store

    async def _get_all_nodes(self, ns: str, label: str, *, page_size: int = 1000) -> list[dict[str, Any]]:
        results: list[dict[str, Any]] = []
        id_gt: str | None = None
        while True:
            batch = await self._store.match_nodes(ns, label, id_gt=id_gt, limit=page_size)
            if not batch:
                break
            for row in batch:
                item = dict(row)
                props = item.get("properties")
                if isinstance(props, Mapping):
                    for k, v in props.items():
                        item.setdefault(k, v)
                results.append(item)
            if len(batch) < page_size:
                break
            last_id = batch[-1].get("id")
            if not isinstance(last_id, str) or last_id == id_gt:
                break
            id_gt = last_id
        return results

    async def _get_all_edges(
        self,
        ns: str,
        *,
        from_label: str | None = None,
        to_label: str | None = None,
        edge_type: str | None = None,
        from_id: str | None = None,
        to_id: str | None = None,
        current_only: bool = True,
        page_size: int = 1000,
    ) -> list[dict[str, Any]]:
        results: list[dict[str, Any]] = []
        skip = 0
        while True:
            batch = await self._store.match_edges(
                ns,
                from_label=from_label,
                to_label=to_label,
                edge_type=edge_type,
                from_id=from_id,
                to_id=to_id,
                current_only=current_only,
                skip=skip,
                limit=page_size,
            )
            if not batch:
                break
            for row in batch:
                item = dict(row)
                props = item.get("properties")
                if isinstance(props, Mapping):
                    for k, v in props.items():
                        item.setdefault(k, v)
                results.append(item)
            if len(batch) < page_size:
                break
            skip += len(batch)
        return results

    # ------------------------------------------------------------------
    # Entities
    # ------------------------------------------------------------------

    async def upsert_entity(
        self,
        ns: str,
        entity_type: str,
        name: str,
        *,
        aliases: Sequence[str] | None = None,
        external_ids: Mapping[str, str] | None = None,
        properties: Mapping[str, Any] | None = None,
        placeholder: bool = False,
        schema: Schema | None = None,
        schema_mode: ValidationMode | None = None,
        now: str | None = None,
    ) -> dict[str, Any]:
        """Idempotently create or merge an Entity node.

        Applies schema alias rewrites (never synonyms), validates against the
        optional schema, merges aliases/properties, and raises
        ``ConflictError(code="external_id_conflict")`` on conflicting external IDs.
        """
        if not name or not str(name).strip():
            raise ValidationError("Entity name cannot be empty", code="invalid_input", field="name")
        if not entity_type or not str(entity_type).strip():
            raise ValidationError("Entity type cannot be empty", code="invalid_input", field="type")

        canon_type = schema.canonicalize_entity_type(entity_type) if schema else entity_type
        violations: list[SchemaViolation] = []
        if schema is not None:
            violations = schema.validate_entity(canon_type, properties, mode=schema_mode)

        eid = make_entity_id(canon_type, name)
        ts = now or _utc_now()
        existing = await self._store.get_node(ns, LABEL_ENTITY, eid)

        incoming_aliases = _dedupe_strs(aliases)
        incoming_ext = dict(external_ids or {})
        incoming_props = dict(properties or {})

        if existing is None:
            doc: dict[str, Any] = {
                "id": eid,
                "type": canon_type,
                "name": str(name).strip(),
                "aliases": incoming_aliases,
                "external_ids": incoming_ext,
                "properties": incoming_props,
                "placeholder": bool(placeholder),
                "created_at": ts,
                "updated_at": ts,
                "relevance": 1.0,
            }
            created = True
        else:
            merged_ext = _merge_external_ids(
                existing.get("external_ids") or {},
                incoming_ext,
                entity_id=eid,
            )
            merged_aliases = _dedupe_strs([*(existing.get("aliases") or []), *incoming_aliases])
            merged_props = {**(existing.get("properties") or {}), **incoming_props}
            is_placeholder = bool(existing.get("placeholder", False)) and bool(placeholder)
            doc = {
                **dict(existing),
                "id": eid,
                "type": existing.get("type") or canon_type,
                "name": existing.get("name") or str(name).strip(),
                "aliases": merged_aliases,
                "external_ids": merged_ext,
                "properties": merged_props,
                "placeholder": is_placeholder,
                "updated_at": ts,
            }
            created = False

        await self._store.upsert_node(ns, LABEL_ENTITY, eid, doc)
        if violations:
            doc = {**doc, "_schema_warnings": [v.message for v in violations]}
        return {"entity": doc, "created": created, "warnings": violations}

    async def get_entity(self, ns: str, entity_id: str) -> dict[str, Any] | None:
        node = await self._store.get_node(ns, LABEL_ENTITY, entity_id)
        return dict(node) if node is not None else None

    async def require_entity(self, ns: str, entity_id: str) -> dict[str, Any]:
        node = await self.get_entity(ns, entity_id)
        if node is None:
            raise NotFoundError(
                "entity",
                entity_id,
                f"Entity '{entity_id}' not found in namespace '{ns}'",
                code="entity_not_found",
                field="entity_id",
                hint="Create the entity first or pass placeholders=True.",
            )
        return node

    async def list_entities(
        self,
        ns: str,
        *,
        entity_type: str | None = None,
        include_placeholders: bool = True,
        limit: int = 50,
        cursor: str | None = None,
        schema: Schema | None = None,
    ) -> dict[str, Any]:
        nodes = await self._get_all_nodes(ns, LABEL_ENTITY)
        target_type = schema.canonicalize_entity_type(entity_type) if (schema and entity_type) else entity_type
        filtered: list[dict[str, Any]] = []
        for n in nodes:
            if target_type is not None and n.get("type") != target_type:
                continue
            if not include_placeholders and n.get("placeholder"):
                continue
            filtered.append(n)
        filtered.sort(key=lambda r: str(r.get("id", "")))
        return _paginate_list(filtered, limit=limit, cursor=cursor)

    async def find_entities(
        self,
        ns: str,
        query: str,
        *,
        entity_type: str | None = None,
        fuzzy: bool = False,
        threshold: float = 0.6,
        limit: int = 20,
        schema: Schema | None = None,
    ) -> list[dict[str, Any]]:
        """Find entities by exact normalized match or fuzzy similarity."""
        nq = normalize_term(query)
        if not nq:
            return []
        target_type = schema.canonicalize_entity_type(entity_type) if (schema and entity_type) else entity_type
        nodes = await self._get_all_nodes(ns, LABEL_ENTITY)
        scored: list[tuple[float, dict[str, Any]]] = []
        for n in nodes:
            if target_type is not None and n.get("type") != target_type:
                continue
            candidates = [str(n.get("name") or ""), *(str(a) for a in (n.get("aliases") or []))]
            best = 0.0
            for c in candidates:
                nc = normalize_term(c)
                if not nc:
                    continue
                if nc == nq:
                    best = 1.0
                    break
                if nq in nc:
                    best = max(best, 0.85)
                if fuzzy:
                    best = max(best, similarity(nq, nc))
            if best >= (threshold if fuzzy else 0.85):
                scored.append((best, {**n, "score": round(best, 4)}))
        scored.sort(key=lambda x: (-x[0], str(x[1].get("id", ""))))
        return [item for _, item in scored[:limit]]

    async def update_entity(
        self,
        ns: str,
        entity_id: str,
        *,
        name: str | None = None,
        aliases: Sequence[str] | None = None,
        external_ids: Mapping[str, str] | None = None,
        properties: Mapping[str, Any] | None = None,
        placeholder: bool | None = None,
        schema: Schema | None = None,
        schema_mode: ValidationMode | None = None,
        now: str | None = None,
    ) -> dict[str, Any]:
        existing = await self.require_entity(ns, entity_id)
        merged_props = {**(existing.get("properties") or {}), **(properties or {})}
        if schema is not None:
            schema.validate_entity(str(existing.get("type") or ""), merged_props, mode=schema_mode)

        merged_ext = _merge_external_ids(
            existing.get("external_ids") or {},
            external_ids or {},
            entity_id=entity_id,
        )
        merged_aliases = (
            _dedupe_strs([*(existing.get("aliases") or []), *aliases])
            if aliases is not None
            else list(existing.get("aliases") or [])
        )
        doc = {
            **existing,
            "name": name.strip() if name is not None else existing.get("name"),
            "aliases": merged_aliases,
            "external_ids": merged_ext,
            "properties": merged_props,
            "placeholder": bool(placeholder) if placeholder is not None else bool(existing.get("placeholder", False)),
            "updated_at": now or _utc_now(),
        }
        await self._store.upsert_node(ns, LABEL_ENTITY, entity_id, doc)
        return doc

    async def retype_entity(
        self,
        ns: str,
        entity_id: str,
        new_type: str,
        *,
        schema: Schema | None = None,
        schema_mode: ValidationMode | None = None,
        now: str | None = None,
    ) -> dict[str, Any]:
        """Retype an entity to a new canonical ID and rewrite all incident edges."""
        existing = await self.require_entity(ns, entity_id)
        canon_type = schema.canonicalize_entity_type(new_type) if schema else new_type
        if schema is not None:
            schema.validate_entity(canon_type, existing.get("properties"), mode=schema_mode)

        new_id = make_entity_id(canon_type, str(existing.get("name") or entity_id))
        if new_id == entity_id:
            updated = {**existing, "type": canon_type, "updated_at": now or _utc_now()}
            await self._store.upsert_node(ns, LABEL_ENTITY, entity_id, updated)
            return {"old_id": entity_id, "new_id": new_id, "rewritten_edges": 0, "entity": updated}

        ts = now or _utc_now()
        new_doc = {
            **existing,
            "id": new_id,
            "type": canon_type,
            "updated_at": ts,
        }
        await self._store.upsert_node(ns, LABEL_ENTITY, new_id, new_doc)

        rewritten = await self._rewrite_incident_edges(ns, entity_id, new_id)
        await self._store.delete_node(ns, LABEL_ENTITY, entity_id)
        return {
            "old_id": entity_id,
            "new_id": new_id,
            "rewritten_edges": len(rewritten),
            "entity": new_doc,
        }

    async def delete_entity(self, ns: str, entity_id: str) -> dict[str, Any]:
        existing = await self.get_entity(ns, entity_id)
        if existing is None:
            return {"deleted": False, "id": entity_id, "deleted_edges": 0}

        outgoing = await self._get_all_edges(ns, from_id=entity_id, current_only=False)
        incoming = await self._get_all_edges(ns, to_id=entity_id, current_only=False)
        seen_keys: set[tuple[str, int]] = set()
        deleted_edges = 0
        for row in [*outgoing, *incoming]:
            eid = str(row.get("edge_id") or row.get("id") or "")
            rev = int(row.get("revision") or 1)
            if (eid, rev) in seen_keys:
                continue
            seen_keys.add((eid, rev))
            await self._store.delete_edges(ns, eid, revisions=[rev])
            deleted_edges += 1

        await self._store.delete_node(ns, LABEL_ENTITY, entity_id)
        return {"deleted": True, "id": entity_id, "deleted_edges": deleted_edges}

    async def entity_evidence(self, ns: str, entity_id: str) -> list[dict[str, Any]]:
        return await self._get_evidence_for_target(ns, entity_id)

    # ------------------------------------------------------------------
    # Relations (bitemporal state machine)
    # ------------------------------------------------------------------

    async def create_relation(
        self,
        ns: str,
        from_id: str,
        rel_type: str,
        to_id: str,
        *,
        properties: Mapping[str, Any] | None = None,
        event_time: str | None = None,
        valid_to: str | None = None,
        known_at: str | None = None,
        evidence: Sequence[dict[str, Any]] | None = None,
        certified: Mapping[str, Any] | None = None,
        placeholders: bool = False,
        schema: Schema | None = None,
        schema_mode: ValidationMode | None = None,
        now: str | None = None,
    ) -> dict[str, Any]:
        """Create or version a bitemporal relation edge between two entities."""
        canon_rel = schema.canonicalize_relation_type(rel_type) if schema else rel_type
        norm_rel = normalize_rel_type(canon_rel)
        ts = now or _utc_now()
        eff_known = known_at or ts

        from_node = await self.get_entity(ns, from_id)
        if from_node is None:
            if not placeholders:
                raise NotFoundError(
                    "entity",
                    from_id,
                    f"Source entity '{from_id}' not found",
                    code="entity_not_found",
                    field="from_entity",
                    hint="Create the source entity first or pass placeholders=True.",
                )
            from_type, from_name = _split_entity_id(from_id)
            from_node = (await self.upsert_entity(ns, from_type, from_name, placeholder=True, now=ts))["entity"]

        to_node = await self.get_entity(ns, to_id)
        if to_node is None:
            if not placeholders:
                raise NotFoundError(
                    "entity",
                    to_id,
                    f"Target entity '{to_id}' not found",
                    code="entity_not_found",
                    field="to_entity",
                    hint="Create the target entity first or pass placeholders=True.",
                )
            to_type, to_name = _split_entity_id(to_id)
            to_node = (await self.upsert_entity(ns, to_type, to_name, placeholder=True, now=ts))["entity"]

        violations: list[SchemaViolation] = []
        if schema is not None:
            violations = schema.validate_relation(
                norm_rel,
                from_type=str(from_node.get("type") or ""),
                to_type=str(to_node.get("type") or ""),
                properties=properties,
                mode=schema_mode,
            )

        rid = make_relation_id(from_id, norm_rel, to_id)
        current = await self._store.get_current_edge(ns, rid)
        new_props = dict(properties or {})
        new_ev = list(evidence or [])

        if current is not None:
            curr_rel = _edge_to_relation(current)
            # Idempotent no-op if identical content
            if (
                curr_rel["properties"] == new_props
                and curr_rel["event_time"] == event_time
                and curr_rel["valid_to"] == valid_to
                and (not new_ev or curr_rel["evidence"] == new_ev)
            ):
                return {"relation": curr_rel, "created": False, "warnings": violations}

            if curr_rel.get("certified"):
                raise ConflictError(
                    "relation",
                    rid,
                    f"Relation '{rid}' is certified and cannot be overwritten automatically",
                    code="relation_certified",
                    field="certified",
                    hint="Revoke certification with relations.certify(..., revoke=True) before modifying.",
                )

            next_rev = curr_rel["revision"] + 1
            retired_props = {
                **(current.get("props") or {}),
                "is_current": False,
                "valid_to": curr_rel.get("valid_to") or event_time or ts,
                "invalidated_by": f"{rid}#r{next_rev}",
            }
            await self._store.update_current_edge(ns, rid, retired_props)
            created = False
        else:
            next_rev = 1
            created = True

        edge_doc: dict[str, Any] = {
            "id": rid,
            "from_entity": from_id,
            "type": norm_rel,
            "to_entity": to_id,
            "properties": new_props,
            "evidence": new_ev,
            "event_time": event_time,
            "valid_to": valid_to,
            "known_at": eff_known,
            "revision": next_rev,
            "is_current": True,
            "invalidated_by": None,
            "certified": dict(certified) if certified else None,
            "corrections": [],
            "relevance": 1.0,
        }
        await self._store.create_edge(
            ns,
            norm_rel,
            rid,
            LABEL_ENTITY,
            from_id,
            LABEL_ENTITY,
            to_id,
            edge_doc,
            revision=next_rev,
            is_current=True,
        )
        return {"relation": edge_doc, "created": created, "warnings": violations}

    async def get_relation(self, ns: str, relation_id: str) -> dict[str, Any] | None:
        versions = await self._store.list_edge_versions(ns, relation_id)
        if not versions:
            return None
        current = [v for v in versions if v.get("is_current")]
        row = current[-1] if current else versions[-1]
        return _edge_to_relation(row)

    async def require_relation(self, ns: str, relation_id: str) -> dict[str, Any]:
        rel = await self.get_relation(ns, relation_id)
        if rel is None:
            raise NotFoundError(
                "relation",
                relation_id,
                f"Relation '{relation_id}' not found in namespace '{ns}'",
                code="relation_not_found",
                field="relation_id",
            )
        return rel

    async def list_relations(
        self,
        ns: str,
        *,
        from_id: str | None = None,
        to_id: str | None = None,
        rel_type: str | None = None,
        current_only: bool = True,
        limit: int = 50,
        cursor: str | None = None,
        schema: Schema | None = None,
    ) -> dict[str, Any]:
        norm_type = None
        if rel_type is not None:
            canon = schema.canonicalize_relation_type(rel_type) if schema else rel_type
            norm_type = normalize_rel_type(canon)
        rows = await self._get_all_edges(
            ns,
            from_label=LABEL_ENTITY,
            to_label=LABEL_ENTITY,
            edge_type=norm_type,
            from_id=from_id,
            to_id=to_id,
            current_only=current_only,
        )
        rels = [
            _edge_to_relation(r)
            for r in rows
            if str(r.get("type") or r.get("edge_type") or "") not in _STRUCTURAL_EDGE_TYPES
        ]
        rels.sort(key=lambda r: (r["id"], -r["revision"]))
        return _paginate_list(rels, limit=limit, cursor=cursor)

    async def list_relation_versions(self, ns: str, relation_id: str) -> list[dict[str, Any]]:
        rows = await self._store.list_edge_versions(ns, relation_id)
        versions = [_edge_to_relation(r) for r in rows]
        versions.sort(key=lambda r: r["revision"])
        return versions

    async def relation_evidence(self, ns: str, relation_id: str) -> list[dict[str, Any]]:
        rel = await self.get_relation(ns, relation_id)
        inline = list(rel.get("evidence") or []) if rel else []
        linked = await self._get_evidence_for_target(ns, relation_id)
        return [*inline, *linked]

    async def update_relation(
        self,
        ns: str,
        relation_id: str,
        *,
        properties: Mapping[str, Any] | None = None,
        evidence: Sequence[dict[str, Any]] | None = None,
        event_time: str | None = None,
        valid_to: str | None = None,
        known_at: str | None = None,
        schema: Schema | None = None,
        schema_mode: ValidationMode | None = None,
        now: str | None = None,
    ) -> dict[str, Any]:
        """Append a new versioned revision of an existing relation."""
        curr = await self.require_relation(ns, relation_id)
        if curr.get("certified"):
            raise ConflictError(
                "relation",
                relation_id,
                f"Relation '{relation_id}' is certified and cannot be updated",
                code="relation_certified",
                field="certified",
                hint="Revoke certification before updating this relation.",
            )
        merged_props = {**curr["properties"], **(properties or {})}
        if schema is not None:
            from_node = await self.get_entity(ns, curr["from_entity"])
            to_node = await self.get_entity(ns, curr["to_entity"])
            schema.validate_relation(
                curr["type"],
                from_type=str(from_node.get("type")) if from_node else None,
                to_type=str(to_node.get("type")) if to_node else None,
                properties=merged_props,
                mode=schema_mode,
            )

        ts = now or _utc_now()
        next_rev = curr["revision"] + 1
        rel_type = curr["type"]

        raw_curr = await self._store.get_current_edge(ns, relation_id)
        if raw_curr is not None:
            retired_props = {
                **(raw_curr.get("props") or raw_curr.get("properties") or {}),
                "is_current": False,
                "valid_to": curr.get("valid_to") or event_time or ts,
                "invalidated_by": f"{relation_id}#r{next_rev}",
            }
            await self._store.update_current_edge(ns, relation_id, retired_props)

        new_doc: dict[str, Any] = {
            **curr,
            "properties": merged_props,
            "evidence": list(evidence) if evidence is not None else curr["evidence"],
            "event_time": event_time if event_time is not None else curr["event_time"],
            "valid_to": valid_to,
            "known_at": known_at or ts,
            "revision": next_rev,
            "is_current": True,
            "invalidated_by": None,
            "corrections": [],
        }
        await self._store.create_edge(
            ns,
            rel_type,
            relation_id,
            LABEL_ENTITY,
            curr["from_entity"],
            LABEL_ENTITY,
            curr["to_entity"],
            new_doc,
            revision=next_rev,
            is_current=True,
        )
        return new_doc

    async def correct_relation(
        self,
        ns: str,
        relation_id: str,
        *,
        properties: Mapping[str, Any] | None = None,
        event_time: str | None = None,
        valid_to: str | None = None,
        reason: str | None = None,
        actor: str | None = None,
        now: str | None = None,
    ) -> dict[str, Any]:
        """Fix the current revision of a relation in place without bumping revision."""
        curr = await self.require_relation(ns, relation_id)
        if curr.get("certified"):
            raise ConflictError(
                "relation",
                relation_id,
                f"Relation '{relation_id}' is certified and cannot be corrected",
                code="relation_certified",
                field="certified",
                hint="Revoke certification before correcting this relation.",
            )
        ts = now or _utc_now()
        correction = {"at": ts, "actor": actor, "reason": reason}
        updated_doc: dict[str, Any] = {
            **curr,
            "properties": {**curr["properties"], **(properties or {})},
            "event_time": event_time if event_time is not None else curr["event_time"],
            "valid_to": valid_to if valid_to is not None else curr["valid_to"],
            "corrections": [*curr.get("corrections", []), correction],
        }
        await self._store.update_current_edge(ns, relation_id, updated_doc)
        return updated_doc

    async def end_relation(
        self,
        ns: str,
        relation_id: str,
        *,
        at: str | None = None,
        reason: str | None = None,
        actor: str | None = None,
    ) -> dict[str, Any]:
        """Retire (end) the current revision of a relation as of ``at``."""
        curr = await self.require_relation(ns, relation_id)
        if curr.get("certified"):
            raise ConflictError(
                "relation",
                relation_id,
                f"Relation '{relation_id}' is certified and cannot be ended",
                code="relation_certified",
                field="certified",
                hint="Revoke certification before ending this relation.",
            )
        end_ts = at or _utc_now()
        ended_doc: dict[str, Any] = {
            **curr,
            "is_current": False,
            "valid_to": end_ts,
            "invalidated_by": actor or reason or "ended",
        }
        await self._store.update_current_edge(ns, relation_id, ended_doc)
        return ended_doc

    async def certify_relation(
        self,
        ns: str,
        relation_id: str,
        *,
        by: str | None = None,
        note: str | None = None,
        revoke: bool = False,
        now: str | None = None,
    ) -> dict[str, Any]:
        """Set or revoke certification on the current revision of a relation."""
        curr = await self.require_relation(ns, relation_id)
        cert = None if revoke else {"by": by, "note": note, "at": now or _utc_now()}
        updated = {**curr, "certified": cert}
        await self._store.update_current_edge(ns, relation_id, updated)
        return updated

    async def delete_relation(self, ns: str, relation_id: str) -> dict[str, Any]:
        versions = await self._store.list_edge_versions(ns, relation_id)
        if not versions:
            return {"deleted": False, "id": relation_id, "deleted_versions": 0}
        revs = [int(v.get("revision") or 1) for v in versions]
        await self._store.delete_edges(ns, relation_id, revisions=revs)
        return {"deleted": True, "id": relation_id, "deleted_versions": len(revs)}

    # ------------------------------------------------------------------
    # Preferences (versioned)
    # ------------------------------------------------------------------

    async def create_preference(
        self,
        ns: str,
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
        now: str | None = None,
    ) -> dict[str, Any]:
        if not (0.0 <= float(strength) <= 1.0):
            raise ValidationError(
                "Preference strength must be between 0.0 and 1.0",
                code="invalid_input",
                field="strength",
            )
        ts = now or _utc_now()
        if await self.get_entity(ns, subject_entity) is None:
            if not placeholders:
                raise NotFoundError(
                    "entity",
                    subject_entity,
                    f"Subject entity '{subject_entity}' not found",
                    code="entity_not_found",
                    field="subject_entity",
                )
            s_type, s_name = _split_entity_id(subject_entity)
            await self.upsert_entity(ns, s_type, s_name, placeholder=True, now=ts)

        pid = make_preference_id(subject_entity, stance, key, value_entity)
        existing_edge = await self._store.get_current_edge(ns, pid)
        next_rev = 1
        if existing_edge is not None:
            curr = _edge_to_preference_version(existing_edge)
            next_rev = curr["revision"] + 1
            retired = {
                **(existing_edge.get("props") or existing_edge.get("properties") or {}),
                "is_current": False,
                "valid_to": event_time or ts,
                "invalidated_by": f"{pid}#r{next_rev}",
            }
            await self._store.update_current_edge(ns, pid, retired)

        doc: dict[str, Any] = {
            "id": pid,
            "subject_entity": subject_entity,
            "stance": stance,
            "key": key,
            "value_entity": value_entity,
            "strength": float(strength),
            "properties": dict(properties or {}),
            "evidence": list(evidence or []),
            "event_time": event_time,
            "valid_to": None,
            "known_at": known_at or ts,
            "revision": next_rev,
            "is_current": True,
            "invalidated_by": None,
        }
        await self._store.upsert_node(ns, LABEL_PREFERENCE, pid, doc)
        await self._store.create_edge(
            ns,
            EDGE_PREFERENCE,
            pid,
            LABEL_ENTITY,
            subject_entity,
            LABEL_PREFERENCE,
            pid,
            doc,
            revision=next_rev,
            is_current=True,
        )
        return doc

    async def get_preference(self, ns: str, preference_id: str) -> dict[str, Any] | None:
        node = await self._store.get_node(ns, LABEL_PREFERENCE, preference_id)
        return dict(node) if node is not None else None

    async def list_preferences(
        self,
        ns: str,
        *,
        subject: str | None = None,
        key: str | None = None,
        stance: str | None = None,
        current_only: bool = True,
        limit: int = 50,
        cursor: str | None = None,
    ) -> dict[str, Any]:
        nodes = await self._get_all_nodes(ns, LABEL_PREFERENCE)
        out: list[dict[str, Any]] = []
        for n in nodes:
            if subject is not None and n.get("subject_entity") != subject:
                continue
            if key is not None and normalize_term(str(n.get("key") or "")) != normalize_term(key):
                continue
            if stance is not None and n.get("stance") != stance:
                continue
            if current_only and not n.get("is_current", True):
                continue
            out.append(n)
        out.sort(key=lambda r: str(r.get("id", "")))
        return _paginate_list(out, limit=limit, cursor=cursor)

    async def list_preference_versions(self, ns: str, preference_id: str) -> list[dict[str, Any]]:
        rows = await self._store.list_edge_versions(ns, preference_id)
        versions = [_edge_to_preference_version(r) for r in rows]
        versions.sort(key=lambda r: r["revision"])
        return versions

    async def update_preference(
        self,
        ns: str,
        preference_id: str,
        *,
        stance: str | None = None,
        strength: float | None = None,
        value_entity: str | None = None,
        properties: Mapping[str, Any] | None = None,
        evidence: Sequence[dict[str, Any]] | None = None,
        event_time: str | None = None,
        now: str | None = None,
    ) -> dict[str, Any]:
        curr = await self.get_preference(ns, preference_id)
        if curr is None:
            raise NotFoundError(
                "preference",
                preference_id,
                f"Preference '{preference_id}' not found",
                code="preference_not_found",
                field="preference_id",
            )
        new_strength = float(strength) if strength is not None else float(curr.get("strength", 1.0))
        if not (0.0 <= new_strength <= 1.0):
            raise ValidationError(
                "Preference strength must be between 0.0 and 1.0",
                code="invalid_input",
                field="strength",
            )
        ts = now or _utc_now()
        raw_curr = await self._store.get_current_edge(ns, preference_id)
        next_rev = int(curr.get("revision", 1)) + 1
        if raw_curr is not None:
            retired = {
                **(raw_curr.get("props") or raw_curr.get("properties") or {}),
                "is_current": False,
                "valid_to": event_time or ts,
                "invalidated_by": f"{preference_id}#r{next_rev}",
            }
            await self._store.update_current_edge(ns, preference_id, retired)

        updated: dict[str, Any] = {
            **curr,
            "stance": stance if stance is not None else curr.get("stance"),
            "strength": new_strength,
            "value_entity": value_entity if value_entity is not None else curr.get("value_entity"),
            "properties": {**(curr.get("properties") or {}), **(properties or {})},
            "evidence": list(evidence) if evidence is not None else list(curr.get("evidence") or []),
            "event_time": event_time if event_time is not None else curr.get("event_time"),
            "valid_to": None,
            "known_at": ts,
            "revision": next_rev,
            "is_current": True,
            "invalidated_by": None,
        }
        await self._store.upsert_node(ns, LABEL_PREFERENCE, preference_id, updated)
        await self._store.create_edge(
            ns,
            EDGE_PREFERENCE,
            preference_id,
            LABEL_ENTITY,
            str(curr["subject_entity"]),
            LABEL_PREFERENCE,
            preference_id,
            updated,
            revision=next_rev,
            is_current=True,
        )
        return updated

    async def delete_preference(self, ns: str, preference_id: str) -> dict[str, Any]:
        curr = await self.get_preference(ns, preference_id)
        if curr is None:
            return {"deleted": False, "id": preference_id}
        versions = await self._store.list_edge_versions(ns, preference_id)
        if versions:
            revs = [int(v.get("revision") or 1) for v in versions]
            await self._store.delete_edges(ns, preference_id, revisions=revs)
        await self._store.delete_node(ns, LABEL_PREFERENCE, preference_id)
        return {"deleted": True, "id": preference_id}

    # ------------------------------------------------------------------
    # Decisions
    # ------------------------------------------------------------------

    async def _validate_decision_steps(self, ns: str, steps: Sequence[str] | None) -> list[str]:
        if not steps:
            return []
        validated: list[str] = []
        for step_id in steps:
            rel = await self.get_relation(ns, step_id)
            if rel is None:
                raise NotFoundError(
                    "relation",
                    step_id,
                    f"Decision step references missing relation '{step_id}'",
                    code="relation_not_found",
                    field="steps",
                    hint="Ensure every relation ID in decision.steps exists before creating the decision.",
                )
            validated.append(step_id)
        return validated

    async def create_decision(
        self,
        ns: str,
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
        now: str | None = None,
    ) -> dict[str, Any]:
        if not title or not str(title).strip():
            raise ValidationError("Decision title cannot be empty", code="invalid_input", field="title")
        validated_steps = await self._validate_decision_steps(ns, steps)
        did = make_decision_id(actor_entity, title)
        ts = now or _utc_now()
        doc: dict[str, Any] = {
            "id": did,
            "actor_entity": actor_entity,
            "title": str(title).strip(),
            "summary": summary,
            "rationale": rationale,
            "status": status,
            "outcome_entity": outcome_entity,
            "alternative_entities": list(alternative_entities or []),
            "steps": validated_steps,
            "evidence": list(evidence or []),
            "event_time": event_time,
            "properties": dict(properties or {}),
            "created_at": ts,
            "updated_at": ts,
        }
        await self._store.upsert_node(ns, LABEL_DECISION, did, doc)
        if actor_entity:
            await self._store.create_edge(
                ns,
                EDGE_DECIDED_BY,
                f"{did}:actor:{actor_entity}",
                LABEL_DECISION,
                did,
                LABEL_ENTITY,
                actor_entity,
                {"id": f"{did}:actor:{actor_entity}"},
            )
        if outcome_entity:
            await self._store.create_edge(
                ns,
                EDGE_OUTCOME,
                f"{did}:outcome:{outcome_entity}",
                LABEL_DECISION,
                did,
                LABEL_ENTITY,
                outcome_entity,
                {"id": f"{did}:outcome:{outcome_entity}"},
            )
        for alt in alternative_entities or ():
            await self._store.create_edge(
                ns,
                EDGE_ALTERNATIVE,
                f"{did}:alt:{alt}",
                LABEL_DECISION,
                did,
                LABEL_ENTITY,
                alt,
                {"id": f"{did}:alt:{alt}"},
            )
        return doc

    async def get_decision(self, ns: str, decision_id: str) -> dict[str, Any] | None:
        node = await self._store.get_node(ns, LABEL_DECISION, decision_id)
        return dict(node) if node is not None else None

    async def list_decisions(
        self,
        ns: str,
        *,
        actor: str | None = None,
        status: str | None = None,
        limit: int = 50,
        cursor: str | None = None,
    ) -> dict[str, Any]:
        nodes = await self._get_all_nodes(ns, LABEL_DECISION)
        out: list[dict[str, Any]] = []
        for n in nodes:
            if actor is not None and n.get("actor_entity") != actor:
                continue
            if status is not None and n.get("status") != status:
                continue
            out.append(n)
        out.sort(key=lambda r: str(r.get("id", "")))
        return _paginate_list(out, limit=limit, cursor=cursor)

    async def update_decision(
        self,
        ns: str,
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
        now: str | None = None,
    ) -> dict[str, Any]:
        curr = await self.get_decision(ns, decision_id)
        if curr is None:
            raise NotFoundError(
                "decision",
                decision_id,
                f"Decision '{decision_id}' not found",
                code="decision_not_found",
                field="decision_id",
            )
        validated_steps = (
            await self._validate_decision_steps(ns, steps) if steps is not None else list(curr.get("steps") or [])
        )
        updated: dict[str, Any] = {
            **curr,
            "title": title.strip() if title is not None else curr.get("title"),
            "summary": summary if summary is not None else curr.get("summary"),
            "rationale": rationale if rationale is not None else curr.get("rationale"),
            "status": status if status is not None else curr.get("status"),
            "outcome_entity": outcome_entity if outcome_entity is not None else curr.get("outcome_entity"),
            "alternative_entities": (
                list(alternative_entities)
                if alternative_entities is not None
                else list(curr.get("alternative_entities") or [])
            ),
            "steps": validated_steps,
            "evidence": list(evidence) if evidence is not None else list(curr.get("evidence") or []),
            "properties": {**(curr.get("properties") or {}), **(properties or {})},
            "updated_at": now or _utc_now(),
        }
        await self._store.upsert_node(ns, LABEL_DECISION, decision_id, updated)
        return updated

    async def delete_decision(self, ns: str, decision_id: str) -> dict[str, Any]:
        curr = await self.get_decision(ns, decision_id)
        if curr is None:
            return {"deleted": False, "id": decision_id}
        await self._store.delete_edges_touching_by_type(ns, decision_id, EDGE_DECIDED_BY, label=LABEL_DECISION)
        await self._store.delete_edges_touching_by_type(ns, decision_id, EDGE_OUTCOME, label=LABEL_DECISION)
        await self._store.delete_edges_touching_by_type(ns, decision_id, EDGE_ALTERNATIVE, label=LABEL_DECISION)
        await self._store.delete_node(ns, LABEL_DECISION, decision_id)
        return {"deleted": True, "id": decision_id}

    # ------------------------------------------------------------------
    # Sources, Versions, Chunks, Evidence, source_diff, forget_source
    # ------------------------------------------------------------------

    async def upsert_source(
        self,
        ns: str,
        source_id: str,
        *,
        title: str | None = None,
        uri: str | None = None,
        metadata: Mapping[str, Any] | None = None,
        now: str | None = None,
    ) -> dict[str, Any]:
        sid = make_source_node_id(source_id)
        ts = now or _utc_now()
        existing = await self._store.get_node(ns, LABEL_SOURCE, sid)
        doc: dict[str, Any] = {
            "id": sid,
            "source_id": source_id,
            "title": title if title is not None else (existing.get("title") if existing else None),
            "uri": uri if uri is not None else (existing.get("uri") if existing else None),
            "metadata": {**(existing.get("metadata") or {} if existing else {}), **(metadata or {})},
            "created_at": existing.get("created_at") if existing else ts,
            "updated_at": ts,
        }
        await self._store.upsert_node(ns, LABEL_SOURCE, sid, doc)
        return doc

    async def create_source_version(
        self,
        ns: str,
        source_id: str,
        text: str,
        *,
        chunks: Sequence[Mapping[str, Any]] | None = None,
        chunk_sizes: Sequence[int] | None = None,
        metadata: Mapping[str, Any] | None = None,
        known_at: str | None = None,
    ) -> dict[str, Any]:
        """Create a content-addressed ``SourceVersion`` and optional ``Chunk`` nodes."""
        normalized = normalize_source_text(text)
        source_doc = await self.upsert_source(ns, source_id, now=known_at)
        sid = source_doc["id"]
        sizes_pair = (int(chunk_sizes[0]), int(chunk_sizes[1])) if chunk_sizes and len(chunk_sizes) >= 2 else None
        from .ids import text_version_id as _text_version_id

        sv_id = _text_version_id(source_id, normalized, sizes_pair)
        existing = await self._store.get_node(ns, LABEL_SOURCE_VERSION, sv_id)
        ts = known_at or _utc_now()

        if existing is not None:
            return {"source_version": dict(existing), "unchanged": True, "chunks": []}

        sv_doc: dict[str, Any] = {
            "id": sv_id,
            "source_id": source_id,
            "source_node_id": sid,
            "text_length": len(normalized),
            "content_hash": hashlib.blake2b(normalized.encode("utf-8"), digest_size=12).hexdigest(),
            "metadata": dict(metadata or {}),
            "known_at": ts,
        }
        await self._store.upsert_node(ns, LABEL_SOURCE_VERSION, sv_id, sv_doc)
        await self._store.create_edge(
            ns,
            EDGE_HAS_VERSION,
            f"{sid}:ver:{sv_id}",
            LABEL_SOURCE,
            sid,
            LABEL_SOURCE_VERSION,
            sv_id,
            {"id": f"{sid}:ver:{sv_id}", "known_at": ts},
        )

        chunk_docs: list[dict[str, Any]] = []
        for idx, ch in enumerate(chunks or ()):
            cid = make_chunk_id(sv_id, idx)
            c_doc: dict[str, Any] = {
                "id": cid,
                "source_id": source_id,
                "source_version": sv_id,
                "index": idx,
                "text": str(ch.get("text", "")),
                "start_offset": ch.get("start_offset"),
                "end_offset": ch.get("end_offset"),
                "section": ch.get("section"),
                "metadata": dict(ch.get("metadata") or {}),
            }
            await self._store.upsert_node(ns, LABEL_CHUNK, cid, c_doc)
            await self._store.create_edge(
                ns,
                EDGE_HAS_CHUNK,
                f"{sv_id}:chunk_edge:{idx}",
                LABEL_SOURCE_VERSION,
                sv_id,
                LABEL_CHUNK,
                cid,
                {"id": f"{sv_id}:chunk_edge:{idx}", "index": idx},
            )
            chunk_docs.append(c_doc)

        return {"source_version": sv_doc, "unchanged": False, "chunks": chunk_docs}

    async def link_evidence(
        self,
        ns: str,
        target_id: str,
        *,
        source_id: str,
        source_version: str,
        target_label: str = LABEL_ENTITY,
        chunk_id: str | None = None,
        quote: str | None = None,
        start_offset: int | None = None,
        end_offset: int | None = None,
        confidence: float = 1.0,
        now: str | None = None,
    ) -> dict[str, Any]:
        ev_id = make_evidence_id(
            target_id,
            source_id,
            source_version,
            chunk_id,
            quote,
            start_offset,
            end_offset,
        )
        doc: dict[str, Any] = {
            "id": ev_id,
            "target_id": target_id,
            "target_label": target_label,
            "source_id": source_id,
            "source_version": source_version,
            "chunk_id": chunk_id,
            "quote": quote,
            "start_offset": start_offset,
            "end_offset": end_offset,
            "confidence": float(confidence),
            "created_at": now or _utc_now(),
        }
        await self._store.upsert_node(ns, LABEL_EVIDENCE, ev_id, doc)
        if chunk_id:
            await self._store.create_edge(
                ns,
                EDGE_FROM_CHUNK,
                f"{ev_id}:from:{chunk_id}",
                LABEL_EVIDENCE,
                ev_id,
                LABEL_CHUNK,
                chunk_id,
                {"id": f"{ev_id}:from:{chunk_id}"},
            )
        if target_label == LABEL_ENTITY:
            await self._store.create_edge(
                ns,
                EDGE_SUPPORTS,
                f"{ev_id}:supports:{target_id}",
                LABEL_EVIDENCE,
                ev_id,
                LABEL_ENTITY,
                target_id,
                {"id": f"{ev_id}:supports:{target_id}"},
            )
        return doc

    async def _get_evidence_for_target(self, ns: str, target_id: str) -> list[dict[str, Any]]:
        nodes = await self._get_all_nodes(ns, LABEL_EVIDENCE)
        out = [n for n in nodes if n.get("target_id") == target_id]
        out.sort(key=lambda r: str(r.get("id", "")))
        return out

    async def list_sources(self, ns: str, *, limit: int = 50, cursor: str | None = None) -> dict[str, Any]:
        nodes = await self._get_all_nodes(ns, LABEL_SOURCE)
        nodes.sort(key=lambda r: str(r.get("id", "")))
        return _paginate_list(nodes, limit=limit, cursor=cursor)

    async def list_source_versions(self, ns: str, source_id: str) -> list[dict[str, Any]]:
        nodes = await self._get_all_nodes(ns, LABEL_SOURCE_VERSION)
        versions = [n for n in nodes if n.get("source_id") == source_id]
        versions.sort(key=lambda r: str(r.get("known_at", "")))
        return versions

    async def compute_source_diff(
        self,
        ns: str,
        old_version_id: str,
        new_version_id: str,
    ) -> dict[str, list[str]]:
        """Compare claims/targets evidenced by ``old_version_id`` vs ``new_version_id``."""
        ev_nodes = await self._get_all_nodes(ns, LABEL_EVIDENCE)
        old_targets = {str(n["target_id"]) for n in ev_nodes if n.get("source_version") == old_version_id}
        new_targets = {str(n["target_id"]) for n in ev_nodes if n.get("source_version") == new_version_id}
        return {
            "kept": sorted(old_targets & new_targets),
            "added": sorted(new_targets - old_targets),
            "retired": sorted(old_targets - new_targets),
        }

    async def forget_source(
        self,
        ns: str,
        source_id: str,
        *,
        mode: str = "retire",
        dry_run: bool = False,
        now: str | None = None,
    ) -> dict[str, Any]:
        """Retire or erase a source and facts exclusively backed by it."""
        if mode not in ("retire", "erase"):
            raise ValidationError(
                f"Invalid forget mode '{mode}'",
                code="invalid_input",
                field="mode",
                hint="Use 'retire' or 'erase'.",
            )
        ts = now or _utc_now()
        sid = make_source_node_id(source_id)
        all_ev = await self._get_all_nodes(ns, LABEL_EVIDENCE)
        source_ev = [e for e in all_ev if e.get("source_id") == source_id]
        other_ev_targets = {str(e.get("target_id")) for e in all_ev if e.get("source_id") != source_id}
        exclusive_targets = sorted({str(e.get("target_id")) for e in source_ev} - other_ev_targets)

        sv_nodes = [n for n in await self._get_all_nodes(ns, LABEL_SOURCE_VERSION) if n.get("source_id") == source_id]
        chunk_nodes = [n for n in await self._get_all_nodes(ns, LABEL_CHUNK) if n.get("source_id") == source_id]

        retired_relations: list[str] = []
        erased_relations: list[str] = []

        if not dry_run:
            for tid in exclusive_targets:
                if tid.startswith("relation:"):
                    rel = await self.get_relation(ns, tid)
                    if rel is None:
                        continue
                    if mode == "retire":
                        if rel.get("is_current") and not rel.get("certified"):
                            await self.end_relation(ns, tid, at=ts, reason=f"source_forgotten:{source_id}")
                            retired_relations.append(tid)
                    else:
                        await self.delete_relation(ns, tid)
                        erased_relations.append(tid)

            if mode == "erase":
                for e in source_ev:
                    eid = str(e["id"])
                    await self._store.delete_edges_touching_by_type(ns, eid, EDGE_FROM_CHUNK, label=LABEL_EVIDENCE)
                    await self._store.delete_edges_touching_by_type(ns, eid, EDGE_SUPPORTS, label=LABEL_EVIDENCE)
                    await self._store.delete_node(ns, LABEL_EVIDENCE, eid)
                for ch in chunk_nodes:
                    await self._store.delete_node(ns, LABEL_CHUNK, str(ch["id"]))
                for sv in sv_nodes:
                    sv_id = str(sv["id"])
                    await self._store.delete_edges_touching_by_type(
                        ns, sv_id, EDGE_HAS_CHUNK, label=LABEL_SOURCE_VERSION
                    )
                    await self._store.delete_node(ns, LABEL_SOURCE_VERSION, sv_id)
                await self._store.delete_edges_touching_by_type(ns, sid, EDGE_HAS_VERSION, label=LABEL_SOURCE)
                await self._store.delete_node(ns, LABEL_SOURCE, sid)

        return {
            "source_id": source_id,
            "mode": mode,
            "dry_run": dry_run,
            "versions_count": len(sv_nodes),
            "chunks_count": len(chunk_nodes),
            "evidence_count": len(source_ev),
            "exclusive_targets": exclusive_targets,
            "retired_relations": retired_relations,
            "erased_relations": erased_relations,
        }

    # ------------------------------------------------------------------
    # Entity Merge & Unmerge
    # ------------------------------------------------------------------

    async def _rewrite_incident_edges(
        self,
        ns: str,
        old_entity_id: str,
        new_entity_id: str,
    ) -> list[dict[str, Any]]:
        """Rewrite all outgoing/incoming edges from ``old_entity_id`` to ``new_entity_id``."""
        outgoing = await self._get_all_edges(ns, from_id=old_entity_id, current_only=False)
        incoming = await self._get_all_edges(ns, to_id=old_entity_id, current_only=False)

        rewrites: list[dict[str, Any]] = []
        seen: set[tuple[str, int]] = set()
        for row in [*outgoing, *incoming]:
            edge_id = str(row.get("edge_id") or row.get("id") or "")
            rev = int(row.get("revision") or 1)
            if (edge_id, rev) in seen:
                continue
            seen.add((edge_id, rev))

            edge_type = str(row.get("type") or row.get("edge_type") or "")
            from_label = str(row.get("from_label") or LABEL_ENTITY)
            to_label = str(row.get("to_label") or LABEL_ENTITY)
            old_from = str(row.get("from_id") or "")
            old_to = str(row.get("to_id") or "")
            new_from = new_entity_id if (from_label == LABEL_ENTITY and old_from == old_entity_id) else old_from
            new_to = new_entity_id if (to_label == LABEL_ENTITY and old_to == old_entity_id) else old_to
            is_current = bool(row.get("is_current", True))
            props = dict(row.get("props") or {})
            if props.get("from_entity") == old_entity_id:
                props["from_entity"] = new_from
            if props.get("to_entity") == old_entity_id:
                props["to_entity"] = new_to
            if props.get("subject_entity") == old_entity_id:
                props["subject_entity"] = new_from

            await self._store.delete_edges(ns, edge_id, revisions=[rev])
            await self._store.create_edge(
                ns,
                edge_type,
                edge_id,
                from_label,
                new_from,
                to_label,
                new_to,
                props,
                revision=rev,
                is_current=is_current,
            )
            rewrites.append(
                {
                    "edge_id": edge_id,
                    "edge_type": edge_type,
                    "from_label": from_label,
                    "to_label": to_label,
                    "old_from": old_from,
                    "old_to": old_to,
                    "new_from": new_from,
                    "new_to": new_to,
                    "revision": rev,
                    "is_current": is_current,
                }
            )
        return rewrites

    async def merge_entities(
        self,
        ns: str,
        survivor_id: str,
        absorbed_id: str,
        *,
        actor: str | None = None,
        note: str | None = None,
        now: str | None = None,
    ) -> dict[str, Any]:
        """Merge ``absorbed_id`` into ``survivor_id``, recording a reversible ``MergeRecord``."""
        if survivor_id == absorbed_id:
            raise ValidationError(
                "Cannot merge an entity into itself",
                code="invalid_input",
                field="absorbed_id",
            )
        survivor = await self.require_entity(ns, survivor_id)
        absorbed = await self.require_entity(ns, absorbed_id)
        ts = now or _utc_now()

        merged_ext = _merge_external_ids(
            survivor.get("external_ids") or {},
            absorbed.get("external_ids") or {},
            entity_id=survivor_id,
        )
        merged_aliases = _dedupe_strs(
            [
                *(survivor.get("aliases") or []),
                str(absorbed.get("name") or ""),
                *(absorbed.get("aliases") or []),
            ]
        )
        # Survivor properties win on conflict
        merged_props = {**(absorbed.get("properties") or {}), **(survivor.get("properties") or {})}
        updated_survivor = {
            **survivor,
            "aliases": merged_aliases,
            "external_ids": merged_ext,
            "properties": merged_props,
            "placeholder": bool(survivor.get("placeholder", False)) and bool(absorbed.get("placeholder", False)),
            "updated_at": ts,
        }
        await self._store.upsert_node(ns, LABEL_ENTITY, survivor_id, updated_survivor)

        rewrites = await self._rewrite_incident_edges(ns, absorbed_id, survivor_id)
        await self._store.delete_node(ns, LABEL_ENTITY, absorbed_id)

        merge_id = f"merge:{_short_hash(survivor_id, absorbed_id, ts)}"
        record: dict[str, Any] = {
            "id": merge_id,
            "survivor_id": survivor_id,
            "absorbed_id": absorbed_id,
            "actor": actor,
            "note": note,
            "rewrites": rewrites,
            "survivor_before": dict(survivor),
            "absorbed_snapshot": dict(absorbed),
            "created_at": ts,
            "unmerged": False,
            "unmerged_at": None,
        }
        await self._store.upsert_node(ns, LABEL_MERGE, merge_id, record)
        return record

    async def list_merges(
        self,
        ns: str,
        *,
        entity_id: str | None = None,
        limit: int = 50,
        cursor: str | None = None,
    ) -> dict[str, Any]:
        nodes = await self._get_all_nodes(ns, LABEL_MERGE)
        if entity_id is not None:
            nodes = [n for n in nodes if n.get("survivor_id") == entity_id or n.get("absorbed_id") == entity_id]
        nodes.sort(key=lambda r: str(r.get("created_at", "")), reverse=True)
        return _paginate_list(nodes, limit=limit, cursor=cursor)

    async def unmerge(self, ns: str, merge_id: str, *, now: str | None = None) -> dict[str, Any]:
        """Reverse a previously recorded entity merge using its ``MergeRecord``."""
        record = await self._store.get_node(ns, LABEL_MERGE, merge_id)
        if record is None:
            raise NotFoundError(
                "merge",
                merge_id,
                f"Merge record '{merge_id}' not found",
                code="not_found",
                field="merge_id",
            )
        if record.get("unmerged"):
            raise ConflictError(
                "merge",
                merge_id,
                f"Merge record '{merge_id}' has already been unmerged",
                code="conflict",
                field="merge_id",
            )

        survivor_id = str(record["survivor_id"])
        absorbed_id = str(record["absorbed_id"])
        absorbed_snapshot = dict(record.get("absorbed_snapshot") or {})
        survivor_before = dict(record.get("survivor_before") or {})

        await self._store.upsert_node(ns, LABEL_ENTITY, absorbed_id, absorbed_snapshot)
        if survivor_before:
            await self._store.upsert_node(ns, LABEL_ENTITY, survivor_id, survivor_before)

        restored_edges = 0
        for rw in record.get("rewrites") or ():
            edge_id = str(rw["edge_id"])
            rev = int(rw["revision"])
            edge_type = str(rw["edge_type"])
            from_label = str(rw["from_label"])
            to_label = str(rw["to_label"])
            versions = await self._store.list_edge_versions(ns, edge_id)
            target = next((v for v in versions if int(v.get("revision") or 1) == rev), None)
            if target is None:
                continue
            props = dict(target.get("props") or {})
            if props.get("from_entity") == rw["new_from"]:
                props["from_entity"] = rw["old_from"]
            if props.get("to_entity") == rw["new_to"]:
                props["to_entity"] = rw["old_to"]
            if props.get("subject_entity") == rw["new_from"]:
                props["subject_entity"] = rw["old_from"]
            await self._store.delete_edges(ns, edge_id, revisions=[rev])
            await self._store.create_edge(
                ns,
                edge_type,
                edge_id,
                from_label,
                str(rw["old_from"]),
                to_label,
                str(rw["old_to"]),
                props,
                revision=rev,
                is_current=bool(rw.get("is_current", True)),
            )
            restored_edges += 1

        updated_record = {
            **dict(record),
            "unmerged": True,
            "unmerged_at": now or _utc_now(),
        }
        await self._store.upsert_node(ns, LABEL_MERGE, merge_id, updated_record)
        return {
            "merge_id": merge_id,
            "survivor_id": survivor_id,
            "absorbed_id": absorbed_id,
            "restored_edges": restored_edges,
            "record": updated_record,
        }

    # ------------------------------------------------------------------
    # Maintenance
    # ------------------------------------------------------------------

    async def decay(
        self,
        ns: str,
        *,
        half_life_days: float = 30.0,
        now: str | None = None,
        min_score: float = 0.0,
        dry_run: bool = False,
    ) -> dict[str, Any]:
        """Apply exponential recency decay to entity relevance scores."""
        if half_life_days <= 0:
            raise ValidationError("half_life_days must be > 0", code="invalid_input", field="half_life_days")
        ref_dt = _parse_dt(now) or datetime.now(timezone.utc)
        nodes = await self._get_all_nodes(ns, LABEL_ENTITY)
        updated = 0
        for n in nodes:
            ts = _parse_dt(n.get("updated_at") or n.get("created_at"))
            if ts is None:
                continue
            age_days = max(0.0, (ref_dt - ts).total_seconds() / 86400.0)
            score = max(min_score, math.pow(0.5, age_days / half_life_days))
            score = round(score, 6)
            if abs(float(n.get("relevance", 1.0)) - score) > 1e-6:
                updated += 1
                if not dry_run:
                    await self._store.upsert_node(ns, LABEL_ENTITY, str(n["id"]), {**n, "relevance": score})
        return {"updated": updated, "scanned": len(nodes), "dry_run": dry_run, "half_life_days": half_life_days}

    async def prune(
        self,
        ns: str,
        *,
        older_than: str | None = None,
        min_relevance: float | None = None,
        orphaned: bool = False,
        max_delete: int = 100,
        dry_run: bool = False,
    ) -> dict[str, Any]:
        """Prune stale, low-relevance, or orphaned entities."""
        cutoff_dt = _parse_dt(older_than)
        nodes = await self._get_all_nodes(ns, LABEL_ENTITY)
        edges = await self._get_all_edges(ns, current_only=True)
        connected: set[str] = set()
        for e in edges:
            connected.add(str(e.get("from_id") or ""))
            connected.add(str(e.get("to_id") or ""))

        candidates: list[str] = []
        for n in nodes:
            nid = str(n["id"])
            matched = False
            if orphaned and nid not in connected:
                matched = True
            if min_relevance is not None and float(n.get("relevance", 1.0)) < min_relevance:
                matched = True
            if cutoff_dt is not None:
                ts = _parse_dt(n.get("updated_at") or n.get("created_at"))
                if ts is not None and ts < cutoff_dt:
                    matched = True
            if matched:
                candidates.append(nid)
            if len(candidates) >= max_delete:
                break

        if not dry_run:
            for nid in candidates:
                await self.delete_entity(ns, nid)
        return {"pruned": candidates, "count": len(candidates), "dry_run": dry_run}

    async def duplicate_entities(
        self,
        ns: str,
        *,
        entity_type: str | None = None,
        threshold: float = 0.82,
        max_comparisons: int = 5000,
    ) -> list[dict[str, Any]]:
        """Scan for candidate duplicate entities within the same type."""
        nodes = await self._get_all_nodes(ns, LABEL_ENTITY)
        if entity_type is not None:
            nodes = [n for n in nodes if n.get("type") == entity_type]
        nodes.sort(key=lambda r: str(r.get("id", "")))

        pairs: list[dict[str, Any]] = []
        comparisons = 0
        for i in range(len(nodes)):
            for j in range(i + 1, len(nodes)):
                if comparisons >= max_comparisons:
                    break
                a, b = nodes[i], nodes[j]
                if a.get("type") != b.get("type"):
                    continue
                comparisons += 1
                score = similarity(str(a.get("name") or ""), str(b.get("name") or ""))
                if score >= threshold:
                    pairs.append(
                        {
                            "entity_a": a["id"],
                            "entity_b": b["id"],
                            "type": a.get("type"),
                            "score": round(score, 4),
                        }
                    )
            if comparisons >= max_comparisons:
                break
        pairs.sort(key=lambda p: -p["score"])
        return pairs

    async def dedupe(
        self,
        ns: str,
        *,
        entity_type: str | None = None,
        threshold: float = 0.92,
        dry_run: bool = False,
        actor: str = "maintenance:dedupe",
    ) -> dict[str, Any]:
        """Find and optionally merge high-confidence duplicate entities."""
        candidates = await self.duplicate_entities(ns, entity_type=entity_type, threshold=threshold)
        merged_ids: list[str] = []
        absorbed: set[str] = set()
        for pair in candidates:
            a, b = pair["entity_a"], pair["entity_b"]
            if a in absorbed or b in absorbed:
                continue
            absorbed.add(b)
            if not dry_run:
                rec = await self.merge_entities(ns, a, b, actor=actor, note=f"auto-dedupe score={pair['score']}")
                merged_ids.append(rec["id"])
            else:
                merged_ids.append(f"{a}<-{b}")
        return {"candidates": candidates, "merges": merged_ids, "count": len(merged_ids), "dry_run": dry_run}

    async def rename_type(
        self,
        ns: str,
        kind: str,
        old_type: str,
        new_type: str,
    ) -> dict[str, Any]:
        """Rename an entity type or relation type across all records in ``ns``."""
        if kind not in ("entity", "relation"):
            raise ValidationError(
                f"Invalid kind '{kind}'",
                code="invalid_input",
                field="kind",
                hint="Use 'entity' or 'relation'.",
            )
        renamed = 0
        if kind == "entity":
            nodes = await self._get_all_nodes(ns, LABEL_ENTITY)
            for n in nodes:
                if n.get("type") == old_type:
                    await self.retype_entity(ns, str(n["id"]), new_type)
                    renamed += 1
        else:
            norm_old = normalize_rel_type(old_type)
            norm_new = normalize_rel_type(new_type)
            rows = await self._get_all_edges(
                ns, from_label=LABEL_ENTITY, to_label=LABEL_ENTITY, edge_type=norm_old, current_only=False
            )
            for r in rows:
                eid = str(r.get("edge_id") or r.get("id") or "")
                rev = int(r.get("revision") or 1)
                from_id = str(r.get("from_id") or "")
                to_id = str(r.get("to_id") or "")
                props = {**(r.get("props") or {}), "type": norm_new}
                await self._store.delete_edges(ns, eid, revisions=[rev])
                await self._store.create_edge(
                    ns,
                    norm_new,
                    eid,
                    LABEL_ENTITY,
                    from_id,
                    LABEL_ENTITY,
                    to_id,
                    props,
                    revision=rev,
                    is_current=bool(r.get("is_current", True)),
                )
                renamed += 1
        return {"kind": kind, "old_type": old_type, "new_type": new_type, "renamed": renamed}

    async def migrate_attributes(
        self,
        ns: str,
        *,
        entity_type: str | None = None,
        rename: Mapping[str, str] | None = None,
        drop: Sequence[str] | None = None,
        defaults: Mapping[str, Any] | None = None,
        dry_run: bool = False,
    ) -> dict[str, Any]:
        """Rename, drop, or backfill entity property attributes in ``ns``."""
        nodes = await self._get_all_nodes(ns, LABEL_ENTITY)
        drop_set = set(drop or ())
        modified = 0
        for n in nodes:
            if entity_type is not None and n.get("type") != entity_type:
                continue
            props = dict(n.get("properties") or {})
            changed = False
            for old_k, new_k in (rename or {}).items():
                if old_k in props:
                    props[new_k] = props.pop(old_k)
                    changed = True
            for k in drop_set:
                if k in props:
                    del props[k]
                    changed = True
            for k, val in (defaults or {}).items():
                if k not in props:
                    props[k] = val
                    changed = True
            if changed:
                modified += 1
                if not dry_run:
                    await self._store.upsert_node(
                        ns, LABEL_ENTITY, str(n["id"]), {**n, "properties": props, "updated_at": _utc_now()}
                    )
        return {"modified": modified, "scanned": len(nodes), "dry_run": dry_run}

    async def doctor(self, ns: str) -> dict[str, Any]:
        """Report namespace health counts and basic diagnostics."""
        node_counts: dict[str, int] = {}
        for label in (
            LABEL_ENTITY,
            LABEL_PREFERENCE,
            LABEL_DECISION,
            LABEL_SOURCE,
            LABEL_SOURCE_VERSION,
            LABEL_CHUNK,
            LABEL_EVIDENCE,
        ):
            count = (await self._store.count_nodes_by_ns(label)).get(ns, 0)
            if count:
                node_counts[label] = int(count)
        edge_counts: dict[str, int] = {}
        current_edges = await self._store.match_edges(ns, current_only=True, limit=100_000)
        for edge in current_edges:
            etype = str(edge.get("type") or edge.get("edge_type") or "")
            if etype:
                edge_counts[etype] = edge_counts.get(etype, 0) + 1
        total_nodes = await self._store.count_nodes_in_ns(ns)
        total_edge_versions = await self._store.count_edge_versions_in_ns(ns)
        return {
            "ns": ns,
            "ok": True,
            "total_nodes": total_nodes,
            "total_edge_versions": total_edge_versions,
            "nodes_by_label": node_counts,
            "edges_by_type": edge_counts,
        }


def _split_entity_id(entity_id: str) -> tuple[str, str]:
    if ":" in entity_id:
        prefix, rest = entity_id.split(":", 1)
        return prefix or "entity", rest or entity_id
    return "entity", entity_id


__all__ = [
    "EDGE_ALTERNATIVE",
    "EDGE_DECIDED_BY",
    "EDGE_FROM_CHUNK",
    "EDGE_HAS_CHUNK",
    "EDGE_HAS_VERSION",
    "EDGE_OUTCOME",
    "EDGE_PREFERENCE",
    "EDGE_SUPPORTS",
    "LABEL_CHUNK",
    "LABEL_DECISION",
    "LABEL_ENTITY",
    "LABEL_EVIDENCE",
    "LABEL_MERGE",
    "LABEL_PREFERENCE",
    "LABEL_SOURCE",
    "LABEL_SOURCE_VERSION",
    "GraphOps",
]
