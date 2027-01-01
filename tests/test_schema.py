"""Tests for TBox schema validation, aliases vs synonyms, versioning, and from_tables."""

from __future__ import annotations

import asyncio
import unittest

from tigermem.errors import ConflictError, ValidationError
from tigermem.schema import (
    EntityTypeSpec,
    ForeignKeySpec,
    PropertySpec,
    RelationTypeSpec,
    Schema,
    TableColumnSpec,
    TableSpec,
    check_schema_version,
    draft_schema_from_tables,
    load_schema,
    save_schema,
)
from tigermem.terms import TermEntry, TermIndex, normalize_term, similarity


class _FakeMetaStore:
    """Minimal in-memory GraphPrimitives subset for schema persistence tests."""

    def __init__(self) -> None:
        self.nodes: dict[tuple[str, str, str], dict] = {}

    async def get_node(self, ns: str, label: str, node_id: str) -> dict | None:
        return self.nodes.get((ns, label, node_id))

    async def upsert_node(self, ns: str, label: str, node_id: str, props: dict) -> None:
        self.nodes[(ns, label, node_id)] = dict(props)


def _sample_schema(mode: str = "warn", version: int = 1) -> Schema:
    return Schema(
        version=version,
        name="org-ontology",
        mode=mode,  # type: ignore[arg-type]
        allow_unknown_types=False,
        entity_types={
            "Person": EntityTypeSpec(
                name="Person",
                definition="A human being.",
                aliases=("Human", "Individual"),
                synonyms=("Employee", "Staff Member"),
                mappings={"schema_org": "https://schema.org/Person"},
                certified=True,
                allow_extra_properties=False,
                properties={
                    "age": PropertySpec(name="age", type="int", required=False, min_value=0, max_value=150),
                    "role": PropertySpec(name="role", type="string", required=True, enum=("eng", "pm", "exec")),
                },
            ),
            "Company": EntityTypeSpec(
                name="Company",
                aliases=("Org", "Organization"),
                synonyms=("Firm", "Employer"),
                properties={
                    "founded": PropertySpec(name="founded", type="date"),
                },
            ),
        },
        relation_types={
            "WORKS_AT": RelationTypeSpec(
                name="WORKS_AT",
                definition="Employment relationship.",
                from_types=("Person",),
                to_types=("Company",),
                aliases=("EMPLOYED_BY",),
                synonyms=("works for", "joined"),
                max_count=1,
                certified=True,
            ),
        },
    )


class TestTermsAndOntology(unittest.TestCase):
    def test_normalize_and_expand_query(self) -> None:
        self.assertEqual(normalize_term("  Staff_Member / Lead "), "staff member lead")
        idx = TermIndex(
            [
                TermEntry("Person", "entity_type", aliases=("Human",), synonyms=("Staff Member",)),
                TermEntry("Language", "entity_type", synonyms=("C++", ".NET")),
            ]
        )
        hits = idx.lookup("staff-member")
        self.assertEqual(len(hits), 1)
        self.assertEqual(hits[0].canonical, "Person")
        self.assertEqual(hits[0].match_kind, "synonym")

        expanded = idx.expand_query("Which staff member uses C++ and .NET?")
        canons = [m.canonical for m in expanded]
        self.assertIn("Person", canons)
        self.assertIn("Language", canons)

        self.assertGreaterEqual(idx.match_score("Human", "Staff Member"), 0.95)
        self.assertGreater(similarity("TigerGraph", "Tiger Graph"), 0.8)


class TestSchema(unittest.TestCase):
    def test_aliases_rewrite_on_write_but_synonyms_do_not(self) -> None:
        s = _sample_schema()
        self.assertEqual(s.canonicalize_entity_type("Human"), "Person")
        self.assertEqual(s.canonicalize_entity_type("Organization"), "Company")
        # Synonyms must NOT rewrite stored type/IDs
        self.assertEqual(s.canonicalize_entity_type("Employee"), "Employee")
        self.assertEqual(s.canonicalize_relation_type("EMPLOYED_BY"), "WORKS_AT")
        self.assertEqual(s.canonicalize_relation_type("works for"), "works for")

        # Synonyms DO match in query-time term index
        idx = s.term_index()
        hits = idx.lookup("Employee")
        self.assertEqual(hits[0].canonical, "Person")
        self.assertEqual(hits[0].match_kind, "synonym")

    def test_validation_modes_off_warn_strict(self) -> None:
        s_off = _sample_schema(mode="off")
        self.assertEqual(s_off.validate_entity("UnknownType", {"bad": 1}), [])

        s_warn = _sample_schema(mode="warn")
        warns = s_warn.validate_entity("Person", {"age": True, "extra": 1})
        codes = {w.code for w in warns}
        self.assertIn("missing_required_property", codes)
        self.assertIn("invalid_property_type", codes)  # bool rejected for int
        self.assertIn("unknown_property", codes)

        s_strict = _sample_schema(mode="strict")
        with self.assertRaises(ValidationError) as ctx:
            s_strict.validate_entity("Person", {"role": "intern"})
        self.assertEqual(ctx.exception.code, "schema_violation")

        with self.assertRaises(ValidationError):
            s_strict.validate_relation("WORKS_AT", from_type="Company", to_type="Person")

        # Valid entity and relation pass
        self.assertEqual(s_strict.validate_entity("Human", {"role": "eng", "age": 30}), [])
        self.assertEqual(s_strict.validate_relation("EMPLOYED_BY", from_type="Human", to_type="Org"), [])

    def test_serialization_roundtrip_preserves_metadata(self) -> None:
        s = _sample_schema(version=3)
        reloaded = Schema.from_dict(s.to_dict())
        self.assertEqual(reloaded.version, 3)
        self.assertTrue(reloaded.entity_types["Person"].certified)
        self.assertEqual(reloaded.entity_types["Person"].mappings["schema_org"], "https://schema.org/Person")
        self.assertEqual(reloaded.relation_types["WORKS_AT"].max_count, 1)
        self.assertEqual(reloaded.relation_types["WORKS_AT"].synonyms, ("works for", "joined"))

    def test_version_check_and_persistence(self) -> None:
        async def run() -> None:
            store = _FakeMetaStore()
            v2 = _sample_schema(version=2)
            await save_schema(store, "ns1", v2)  # type: ignore[arg-type]
            loaded = await load_schema(store, "ns1")  # type: ignore[arg-type]
            self.assertIsNotNone(loaded)
            self.assertEqual(loaded.version, 2)  # type: ignore[union-attr]

            with self.assertRaises(ConflictError) as ctx:
                await save_schema(store, "ns1", _sample_schema(version=1))  # type: ignore[arg-type]
            self.assertEqual(ctx.exception.code, "schema_outdated")

            check_schema_version(2, 2)
            check_schema_version(2, 3)

        asyncio.run(run())

    def test_draft_schema_from_tables(self) -> None:
        tables = [
            TableSpec(
                name="users",
                columns=(
                    TableColumnSpec("id", "BIGINT", nullable=False, primary_key=True),
                    TableColumnSpec("email", "VARCHAR(255)", nullable=False),
                    TableColumnSpec("active", "BOOLEAN", nullable=True),
                ),
            ),
            TableSpec(
                name="orders",
                columns=(
                    TableColumnSpec("id", "INT", nullable=False, primary_key=True),
                    TableColumnSpec("user_id", "INT", nullable=False),
                    TableColumnSpec("total", "DECIMAL(10,2)", nullable=False),
                ),
                foreign_keys=(ForeignKeySpec(column="user_id", ref_table="users"),),
            ),
            TableSpec(
                name="user_tags",
                columns=(
                    TableColumnSpec("user_id", "INT", nullable=False),
                    TableColumnSpec("tag_id", "INT", nullable=False),
                ),
                foreign_keys=(
                    ForeignKeySpec(column="user_id", ref_table="users"),
                    ForeignKeySpec(column="tag_id", ref_table="tags"),
                ),
            ),
        ]
        s = draft_schema_from_tables(tables, name="shop", version=1)
        self.assertIn("users", s.entity_types)
        self.assertIn("orders", s.entity_types)
        # Join table becomes a relation, not an entity
        self.assertNotIn("user_tags", s.entity_types)
        self.assertIn("USER_TAGS", s.relation_types)
        self.assertIn("HAS_USERS", s.relation_types)
        self.assertEqual(s.relation_types["HAS_USERS"].max_count, 1)
        self.assertEqual(s.entity_types["orders"].properties["total"].type, "float")
        self.assertEqual(s.entity_types["users"].properties["active"].type, "bool")


if __name__ == "__main__":
    unittest.main()
