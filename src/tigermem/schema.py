"""Optional TBox schema, ontology validation, versioning, and metadata drafter."""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from datetime import datetime
from typing import Any, Literal, Mapping, Sequence

from tigermem.errors import ConflictError, ValidationError
from tigermem.protocols import GraphPrimitives
from tigermem.terms import TermEntry, TermIndex, normalize_term

PropertyType = Literal["string", "int", "float", "bool", "list", "dict", "date", "datetime", "any"]
ValidationMode = Literal["off", "warn", "strict"]

SCHEMA_NODE_LABEL = "_Meta"
SCHEMA_NODE_ID = "schema"

_VALID_MODES: frozenset[str] = frozenset({"off", "warn", "strict"})
_VALID_PROP_TYPES: frozenset[str] = frozenset(
    {"string", "int", "float", "bool", "list", "dict", "date", "datetime", "any"}
)
_ISO_DATE_RE = re.compile(r"^\d{4}-\d{2}-\d{2}$")


def _to_upper_snake(name: str) -> str:
    s = re.sub(r"[^A-Za-z0-9]+", "_", name.strip())
    s = re.sub(r"([a-z0-9])([A-Z])", r"\1_\2", s)
    return s.strip("_").upper()


@dataclass(frozen=True)
class PropertySpec:
    """Property constraint specification on an entity or relation type."""

    name: str
    type: PropertyType = "any"
    required: bool = False
    description: str | None = None
    enum: tuple[Any, ...] | None = None
    default: Any = None
    min_value: float | None = None
    max_value: float | None = None

    def to_dict(self) -> dict[str, Any]:
        out: dict[str, Any] = {
            "name": self.name,
            "type": self.type,
            "required": self.required,
        }
        if self.description is not None:
            out["description"] = self.description
        if self.enum is not None:
            out["enum"] = list(self.enum)
        if self.default is not None:
            out["default"] = self.default
        if self.min_value is not None:
            out["min_value"] = self.min_value
        if self.max_value is not None:
            out["max_value"] = self.max_value
        return out

    @classmethod
    def from_dict(cls, data: Mapping[str, Any]) -> PropertySpec:
        ptype = str(data.get("type", "any"))
        if ptype not in _VALID_PROP_TYPES:
            raise ValidationError(
                f"Unknown property type '{ptype}'",
                code="invalid_input",
                field="type",
            )
        enum_raw = data.get("enum")
        return cls(
            name=str(data["name"]),
            type=ptype,  # type: ignore[arg-type]
            required=bool(data.get("required", False)),
            description=data.get("description"),
            enum=tuple(enum_raw) if enum_raw is not None else None,
            default=data.get("default"),
            min_value=data.get("min_value"),
            max_value=data.get("max_value"),
        )


@dataclass
class EntityTypeSpec:
    """TBox definition for an entity type."""

    name: str
    description: str | None = None
    definition: str | None = None
    aliases: tuple[str, ...] = ()
    synonyms: tuple[str, ...] = ()
    properties: dict[str, PropertySpec] = field(default_factory=dict)
    mappings: dict[str, Any] = field(default_factory=dict)
    certified: bool = False
    allow_extra_properties: bool = True

    def to_dict(self) -> dict[str, Any]:
        return {
            "name": self.name,
            "description": self.description,
            "definition": self.definition,
            "aliases": list(self.aliases),
            "synonyms": list(self.synonyms),
            "properties": {k: v.to_dict() for k, v in self.properties.items()},
            "mappings": dict(self.mappings),
            "certified": self.certified,
            "allow_extra_properties": self.allow_extra_properties,
        }

    @classmethod
    def from_dict(cls, data: Mapping[str, Any]) -> EntityTypeSpec:
        props_raw = data.get("properties") or {}
        props = {
            k: PropertySpec.from_dict({**v, "name": v.get("name", k)})
            for k, v in props_raw.items()
        }
        return cls(
            name=str(data["name"]),
            description=data.get("description"),
            definition=data.get("definition"),
            aliases=tuple(data.get("aliases") or ()),
            synonyms=tuple(data.get("synonyms") or ()),
            properties=props,
            mappings=dict(data.get("mappings") or {}),
            certified=bool(data.get("certified", False)),
            allow_extra_properties=bool(data.get("allow_extra_properties", True)),
        )


@dataclass
class RelationTypeSpec:
    """TBox definition for a relation type."""

    name: str
    description: str | None = None
    definition: str | None = None
    from_types: tuple[str, ...] = ()
    to_types: tuple[str, ...] = ()
    aliases: tuple[str, ...] = ()
    synonyms: tuple[str, ...] = ()
    max_count: int | None = None
    symmetric: bool = False
    properties: dict[str, PropertySpec] = field(default_factory=dict)
    mappings: dict[str, Any] = field(default_factory=dict)
    certified: bool = False
    allow_extra_properties: bool = True

    def to_dict(self) -> dict[str, Any]:
        return {
            "name": self.name,
            "description": self.description,
            "definition": self.definition,
            "from_types": list(self.from_types),
            "to_types": list(self.to_types),
            "aliases": list(self.aliases),
            "synonyms": list(self.synonyms),
            "max_count": self.max_count,
            "symmetric": self.symmetric,
            "properties": {k: v.to_dict() for k, v in self.properties.items()},
            "mappings": dict(self.mappings),
            "certified": self.certified,
            "allow_extra_properties": self.allow_extra_properties,
        }

    @classmethod
    def from_dict(cls, data: Mapping[str, Any]) -> RelationTypeSpec:
        props_raw = data.get("properties") or {}
        props = {
            k: PropertySpec.from_dict({**v, "name": v.get("name", k)})
            for k, v in props_raw.items()
        }
        return cls(
            name=str(data["name"]),
            description=data.get("description"),
            definition=data.get("definition"),
            from_types=tuple(data.get("from_types") or ()),
            to_types=tuple(data.get("to_types") or ()),
            aliases=tuple(data.get("aliases") or ()),
            synonyms=tuple(data.get("synonyms") or ()),
            max_count=data.get("max_count"),
            symmetric=bool(data.get("symmetric", False)),
            properties=props,
            mappings=dict(data.get("mappings") or {}),
            certified=bool(data.get("certified", False)),
            allow_extra_properties=bool(data.get("allow_extra_properties", True)),
        )


@dataclass(frozen=True)
class SchemaViolation:
    """Single validation issue discovered against a TBox schema."""

    code: str
    message: str
    field: str | None = None
    entity_type: str | None = None
    relation_type: str | None = None
    severity: Literal["warn", "error"] = "warn"


@dataclass(frozen=True)
class TableColumnSpec:
    """Metadata-only column description (never carries row data)."""

    name: str
    type: str = "string"
    nullable: bool = True
    primary_key: bool = False
    description: str | None = None


@dataclass(frozen=True)
class ForeignKeySpec:
    """Metadata-only foreign key relationship description."""

    column: str
    ref_table: str
    ref_column: str = "id"
    relation_name: str | None = None


@dataclass(frozen=True)
class TableSpec:
    """Metadata-only relational table description for schema drafting."""

    name: str
    columns: tuple[TableColumnSpec, ...] = ()
    foreign_keys: tuple[ForeignKeySpec, ...] = ()
    description: str | None = None


def _matches_type(value: Any, expected: PropertyType) -> bool:
    if expected == "any":
        return True
    if expected == "string":
        return isinstance(value, str)
    if expected == "bool":
        return isinstance(value, bool)
    if expected == "int":
        return isinstance(value, int) and not isinstance(value, bool)
    if expected == "float":
        return isinstance(value, (int, float)) and not isinstance(value, bool)
    if expected == "list":
        return isinstance(value, list)
    if expected == "dict":
        return isinstance(value, dict)
    if expected == "date":
        if not isinstance(value, str) or not _ISO_DATE_RE.match(value):
            return False
        try:
            datetime.strptime(value, "%Y-%m-%d")
            return True
        except ValueError:
            return False
    if expected == "datetime":
        if not isinstance(value, str):
            return False
        try:
            datetime.fromisoformat(value.replace("Z", "+00:00"))
            return True
        except ValueError:
            return False
    return False


def _map_sql_type(sql_type: str) -> PropertyType:
    t = sql_type.strip().lower()
    if any(k in t for k in ("bool",)):
        return "bool"
    if any(k in t for k in ("int", "serial", "bigint", "smallint")):
        return "int"
    if any(k in t for k in ("float", "double", "real", "numeric", "decimal")):
        return "float"
    if "timestamp" in t or "datetime" in t:
        return "datetime"
    if t == "date":
        return "date"
    if "json" in t or "map" in t or "dict" in t:
        return "dict"
    if "array" in t or "list" in t or t.endswith("[]"):
        return "list"
    return "string"


class Schema:
    """Optional TBox ontology schema with validation modes, aliases/synonyms, and versioning."""

    def __init__(
        self,
        *,
        version: int = 1,
        name: str | None = None,
        description: str | None = None,
        entity_types: Mapping[str, EntityTypeSpec] | None = None,
        relation_types: Mapping[str, RelationTypeSpec] | None = None,
        mode: ValidationMode = "warn",
        allow_unknown_types: bool = True,
        metadata: Mapping[str, Any] | None = None,
    ) -> None:
        if mode not in _VALID_MODES:
            raise ValidationError(
                f"Invalid schema validation mode '{mode}'",
                code="invalid_input",
                field="mode",
                hint="Use one of: 'off', 'warn', 'strict'.",
            )
        if version < 1:
            raise ValidationError(
                "Schema version must be >= 1",
                code="invalid_input",
                field="version",
            )
        self.version = version
        self.name = name
        self.description = description
        self.entity_types: dict[str, EntityTypeSpec] = dict(entity_types or {})
        self.relation_types: dict[str, RelationTypeSpec] = dict(relation_types or {})
        self.mode: ValidationMode = mode
        self.allow_unknown_types = allow_unknown_types
        self.metadata: dict[str, Any] = dict(metadata or {})

        # Write-time alias lookup maps (NEVER include synonyms!)
        self._entity_alias_map: dict[str, str] = {}
        for canonical, spec in self.entity_types.items():
            self._entity_alias_map[normalize_term(canonical)] = canonical
            for alias in spec.aliases:
                self._entity_alias_map[normalize_term(alias)] = canonical

        self._relation_alias_map: dict[str, str] = {}
        for canonical, spec in self.relation_types.items():
            self._relation_alias_map[normalize_term(canonical)] = canonical
            for alias in spec.aliases:
                self._relation_alias_map[normalize_term(alias)] = canonical

    def canonicalize_entity_type(self, name: str) -> str:
        """Rewrite an entity type alias to its canonical type name on write.

        Synonyms are intentionally NOT rewritten so they never alter stored IDs.
        """
        return self._entity_alias_map.get(normalize_term(name), name)

    def canonicalize_relation_type(self, name: str) -> str:
        """Rewrite a relation type alias to its canonical type name on write.

        Synonyms are intentionally NOT rewritten so they never alter stored IDs.
        """
        return self._relation_alias_map.get(normalize_term(name), name)

    def term_index(self) -> TermIndex:
        """Build a query-time ``TermIndex`` including canonicals, aliases, and synonyms."""
        entries: list[TermEntry] = []
        for canonical, spec in self.entity_types.items():
            entries.append(
                TermEntry(
                    canonical=canonical,
                    kind="entity_type",
                    aliases=spec.aliases,
                    synonyms=spec.synonyms,
                    definition=spec.definition or spec.description,
                )
            )
        for canonical, spec in self.relation_types.items():
            entries.append(
                TermEntry(
                    canonical=canonical,
                    kind="relation_type",
                    aliases=spec.aliases,
                    synonyms=spec.synonyms,
                    definition=spec.definition or spec.description,
                )
            )
        return TermIndex(entries)

    def _validate_properties(
        self,
        properties: Mapping[str, Any] | None,
        specs: Mapping[str, PropertySpec],
        allow_extra: bool,
        *,
        entity_type: str | None = None,
        relation_type: str | None = None,
        severity: Literal["warn", "error"],
    ) -> list[SchemaViolation]:
        props = properties or {}
        violations: list[SchemaViolation] = []
        subject = entity_type or relation_type or "record"

        for prop_name, spec in specs.items():
            if prop_name not in props or props[prop_name] is None:
                if spec.required:
                    violations.append(
                        SchemaViolation(
                            code="missing_required_property",
                            message=f"{subject} is missing required property '{prop_name}'",
                            field=prop_name,
                            entity_type=entity_type,
                            relation_type=relation_type,
                            severity=severity,
                        )
                    )
                continue

            val = props[prop_name]
            if not _matches_type(val, spec.type):
                violations.append(
                    SchemaViolation(
                        code="invalid_property_type",
                        message=f"{subject}.{prop_name} expected type '{spec.type}', got {type(val).__name__}",
                        field=prop_name,
                        entity_type=entity_type,
                        relation_type=relation_type,
                        severity=severity,
                    )
                )
                continue

            if spec.enum is not None and val not in spec.enum:
                violations.append(
                    SchemaViolation(
                        code="invalid_enum_value",
                        message=f"{subject}.{prop_name} value {val!r} not in allowed enum {list(spec.enum)!r}",
                        field=prop_name,
                        entity_type=entity_type,
                        relation_type=relation_type,
                        severity=severity,
                    )
                )

            if isinstance(val, (int, float)) and not isinstance(val, bool):
                if spec.min_value is not None and val < spec.min_value:
                    violations.append(
                        SchemaViolation(
                            code="value_below_min",
                            message=f"{subject}.{prop_name} value {val} is below minimum {spec.min_value}",
                            field=prop_name,
                            entity_type=entity_type,
                            relation_type=relation_type,
                            severity=severity,
                        )
                    )
                if spec.max_value is not None and val > spec.max_value:
                    violations.append(
                        SchemaViolation(
                            code="value_above_max",
                            message=f"{subject}.{prop_name} value {val} exceeds maximum {spec.max_value}",
                            field=prop_name,
                            entity_type=entity_type,
                            relation_type=relation_type,
                            severity=severity,
                        )
                    )

        if not allow_extra:
            for key in props:
                if key not in specs:
                    violations.append(
                        SchemaViolation(
                            code="unknown_property",
                            message=f"{subject} has undeclared property '{key}'",
                            field=key,
                            entity_type=entity_type,
                            relation_type=relation_type,
                            severity=severity,
                        )
                    )

        return violations

    def validate_entity(
        self,
        entity_type: str,
        properties: Mapping[str, Any] | None = None,
        *,
        mode: ValidationMode | None = None,
    ) -> list[SchemaViolation]:
        """Validate an entity write against the schema."""
        active_mode = mode if mode is not None else self.mode
        if active_mode == "off":
            return []
        severity: Literal["warn", "error"] = "error" if active_mode == "strict" else "warn"
        canonical = self.canonicalize_entity_type(entity_type)
        spec = self.entity_types.get(canonical)
        violations: list[SchemaViolation] = []

        if spec is None:
            if not self.allow_unknown_types:
                violations.append(
                    SchemaViolation(
                        code="unknown_entity_type",
                        message=f"Unknown entity type '{entity_type}'",
                        field="type",
                        entity_type=entity_type,
                        severity=severity,
                    )
                )
        else:
            violations.extend(
                self._validate_properties(
                    properties,
                    spec.properties,
                    spec.allow_extra_properties,
                    entity_type=canonical,
                    severity=severity,
                )
            )

        if active_mode == "strict" and violations:
            raise ValidationError(
                violations[0].message,
                code="schema_violation",
                field=violations[0].field,
                hint="Conform entity type/properties to the active schema or lower schema mode.",
            )
        return violations

    def validate_relation(
        self,
        rel_type: str,
        from_type: str | None = None,
        to_type: str | None = None,
        properties: Mapping[str, Any] | None = None,
        *,
        mode: ValidationMode | None = None,
    ) -> list[SchemaViolation]:
        """Validate a relation write against the schema."""
        active_mode = mode if mode is not None else self.mode
        if active_mode == "off":
            return []
        severity: Literal["warn", "error"] = "error" if active_mode == "strict" else "warn"
        canonical = self.canonicalize_relation_type(rel_type)
        spec = self.relation_types.get(canonical)
        violations: list[SchemaViolation] = []

        if spec is None:
            if not self.allow_unknown_types:
                violations.append(
                    SchemaViolation(
                        code="unknown_relation_type",
                        message=f"Unknown relation type '{rel_type}'",
                        field="type",
                        relation_type=rel_type,
                        severity=severity,
                    )
                )
        else:
            if spec.from_types and from_type is not None:
                canon_from = self.canonicalize_entity_type(from_type)
                allowed_from = {self.canonicalize_entity_type(t) for t in spec.from_types}
                if canon_from not in allowed_from:
                    violations.append(
                        SchemaViolation(
                            code="invalid_from_type",
                            message=(
                                f"Relation '{canonical}' does not allow source entity type "
                                f"'{from_type}' (allowed: {sorted(allowed_from)})"
                            ),
                            field="from_entity",
                            relation_type=canonical,
                            severity=severity,
                        )
                    )
            if spec.to_types and to_type is not None:
                canon_to = self.canonicalize_entity_type(to_type)
                allowed_to = {self.canonicalize_entity_type(t) for t in spec.to_types}
                if canon_to not in allowed_to:
                    violations.append(
                        SchemaViolation(
                            code="invalid_to_type",
                            message=(
                                f"Relation '{canonical}' does not allow target entity type "
                                f"'{to_type}' (allowed: {sorted(allowed_to)})"
                            ),
                            field="to_entity",
                            relation_type=canonical,
                            severity=severity,
                        )
                    )
            violations.extend(
                self._validate_properties(
                    properties,
                    spec.properties,
                    spec.allow_extra_properties,
                    relation_type=canonical,
                    severity=severity,
                )
            )

        if active_mode == "strict" and violations:
            raise ValidationError(
                violations[0].message,
                code="schema_violation",
                field=violations[0].field,
                hint="Conform relation type/endpoints/properties to the active schema or lower schema mode.",
            )
        return violations

    def to_dict(self) -> dict[str, Any]:
        return {
            "version": self.version,
            "name": self.name,
            "description": self.description,
            "mode": self.mode,
            "allow_unknown_types": self.allow_unknown_types,
            "metadata": dict(self.metadata),
            "entity_types": {k: v.to_dict() for k, v in self.entity_types.items()},
            "relation_types": {k: v.to_dict() for k, v in self.relation_types.items()},
        }

    @classmethod
    def from_dict(cls, data: Mapping[str, Any]) -> Schema:
        entities_raw = data.get("entity_types") or {}
        relations_raw = data.get("relation_types") or {}
        return cls(
            version=int(data.get("version", 1)),
            name=data.get("name"),
            description=data.get("description"),
            mode=data.get("mode", "warn"),
            allow_unknown_types=bool(data.get("allow_unknown_types", True)),
            metadata=dict(data.get("metadata") or {}),
            entity_types={
                k: EntityTypeSpec.from_dict({**v, "name": v.get("name", k)})
                for k, v in entities_raw.items()
            },
            relation_types={
                k: RelationTypeSpec.from_dict({**v, "name": v.get("name", k)})
                for k, v in relations_raw.items()
            },
        )

    @classmethod
    def from_tables(
        cls,
        tables: Sequence[TableSpec],
        *,
        name: str | None = None,
        version: int = 1,
        mode: ValidationMode = "warn",
        allow_unknown_types: bool = False,
    ) -> Schema:
        """Draft a TBox ``Schema`` from relational table metadata only (no row data)."""
        return draft_schema_from_tables(
            tables,
            name=name,
            version=version,
            mode=mode,
            allow_unknown_types=allow_unknown_types,
        )


def draft_schema_from_tables(
    tables: Sequence[TableSpec],
    *,
    name: str | None = None,
    version: int = 1,
    mode: ValidationMode = "warn",
    allow_unknown_types: bool = False,
) -> Schema:
    """Draft a TBox ``Schema`` purely from table metadata (never inspects user rows)."""
    entity_types: dict[str, EntityTypeSpec] = {}
    relation_types: dict[str, RelationTypeSpec] = {}
    table_names = {t.name for t in tables}

    for table in tables:
        fk_cols = {fk.column for fk in table.foreign_keys}
        props: dict[str, PropertySpec] = {}
        for col in table.columns:
            # Skip foreign key columns on join/entity tables if desired? Keep as props for completeness.
            props[col.name] = PropertySpec(
                name=col.name,
                type=_map_sql_type(col.type),
                required=not col.nullable and not col.primary_key,
                description=col.description,
            )

        # Detect pure join table: >= 2 FKs and no non-FK/non-PK columns
        non_key_cols = [c for c in table.columns if c.name not in fk_cols and not c.primary_key]
        is_join = len(table.foreign_keys) == 2 and len(non_key_cols) == 0

        if is_join:
            fk_a, fk_b = table.foreign_keys[0], table.foreign_keys[1]
            rel_name = _to_upper_snake(table.name)
            relation_types[rel_name] = RelationTypeSpec(
                name=rel_name,
                description=table.description or f"Many-to-many relation from join table {table.name}",
                from_types=(fk_a.ref_table,),
                to_types=(fk_b.ref_table,),
                mappings={"join_table": table.name, "from_column": fk_a.column, "to_column": fk_b.column},
            )
            continue

        entity_types[table.name] = EntityTypeSpec(
            name=table.name,
            description=table.description,
            properties=props,
            mappings={"table": table.name},
        )

        for fk in table.foreign_keys:
            if fk.ref_table not in table_names and not fk.relation_name:
                rel_name = f"REFERENCES_{_to_upper_snake(fk.ref_table)}"
            elif fk.relation_name:
                rel_name = _to_upper_snake(fk.relation_name)
            else:
                rel_name = f"HAS_{_to_upper_snake(fk.ref_table)}"
            # Disambiguate if multiple FKs point to same table
            if rel_name in relation_types:
                existing = relation_types[rel_name]
                if existing.from_types != (table.name,) or existing.to_types != (fk.ref_table,):
                    rel_name = f"{_to_upper_snake(table.name)}_{rel_name}"
            relation_types[rel_name] = RelationTypeSpec(
                name=rel_name,
                description=f"Foreign key {table.name}.{fk.column} -> {fk.ref_table}.{fk.ref_column}",
                from_types=(table.name,),
                to_types=(fk.ref_table,),
                max_count=1,
                mappings={
                    "table": table.name,
                    "column": fk.column,
                    "ref_table": fk.ref_table,
                    "ref_column": fk.ref_column,
                },
            )

    return Schema(
        version=version,
        name=name,
        entity_types=entity_types,
        relation_types=relation_types,
        mode=mode,
        allow_unknown_types=allow_unknown_types,
    )


def check_schema_version(stored_version: int | None, incoming_version: int) -> None:
    """Reject schema writes older than the currently persisted schema version."""
    if stored_version is not None and incoming_version < stored_version:
        raise ConflictError(
            "schema",
            str(incoming_version),
            f"Incoming schema version {incoming_version} is older than stored version {stored_version}",
            code="schema_outdated",
            field="version",
            hint=f"Bump schema version to at least {stored_version} or reload the current schema.",
        )


async def load_schema(store: GraphPrimitives, ns: str) -> Schema | None:
    """Load the persisted TBox schema for namespace ``ns``, if any."""
    node = await store.get_node(ns, SCHEMA_NODE_LABEL, SCHEMA_NODE_ID)
    if node is None:
        return None
    raw = node.get("schema") if isinstance(node, Mapping) else None
    if not isinstance(raw, Mapping):
        return None
    return Schema.from_dict(raw)


async def save_schema(store: GraphPrimitives, ns: str, schema: Schema) -> Schema:
    """Persist ``schema`` into namespace ``ns`` after version monotonicity check."""
    existing = await load_schema(store, ns)
    check_schema_version(existing.version if existing else None, schema.version)
    await store.upsert_node(
        ns,
        SCHEMA_NODE_LABEL,
        SCHEMA_NODE_ID,
        {"id": SCHEMA_NODE_ID, "version": schema.version, "schema": schema.to_dict()},
    )
    return schema


__all__ = [
    "EntityTypeSpec",
    "ForeignKeySpec",
    "PropertySpec",
    "PropertyType",
    "RelationTypeSpec",
    "SCHEMA_NODE_ID",
    "SCHEMA_NODE_LABEL",
    "Schema",
    "SchemaViolation",
    "TableColumnSpec",
    "TableSpec",
    "ValidationMode",
    "check_schema_version",
    "draft_schema_from_tables",
    "load_schema",
    "save_schema",
]
