"""Tests for typed-schema GSQL DDL and loading-job projection exporter."""

from __future__ import annotations

import sys
import tempfile
import unittest
from pathlib import Path

SRC_DIR = Path(__file__).resolve().parents[1] / "src"
if str(SRC_DIR) not in sys.path:
    sys.path.insert(0, str(SRC_DIR))

from tigermem._export_tg_schema import (  # noqa: E402
    export_typed_schema,
    export_typed_schema_to_files,
    map_property_type,
)


class TestExportTGSchema(unittest.TestCase):
    def test_map_property_types(self) -> None:
        self.assertEqual(map_property_type("string"), "STRING")
        self.assertEqual(map_property_type("int"), "INT")
        self.assertEqual(map_property_type("float"), "DOUBLE")
        self.assertEqual(map_property_type("bool"), "BOOL")
        self.assertEqual(map_property_type("datetime"), "DATETIME")
        self.assertEqual(map_property_type("list"), "LIST<STRING>")
        self.assertEqual(map_property_type("unknown_custom"), "STRING")
        self.assertEqual(map_property_type({"type": "integer"}), "INT")

    def test_export_tbox_ddl_and_loading_job(self) -> None:
        tbox = {
            "entity_types": {
                "person": {
                    "description": "A human actor",
                    "properties": {"email": "string", "age": "int", "active": "bool"},
                },
                "select": {  # GSQL reserved keyword must be escaped.
                    "properties": {"score": "float"},
                },
                "project": {
                    "properties": {"tags": "list", "created_at": "datetime"},
                },
            },
            "relation_types": {
                "works_on": {
                    "from_types": ["person"],
                    "to_types": ["project"],
                    "properties": {"role": "string", "weight": "double"},
                },
                "to": {  # Reserved keyword edge name must be escaped.
                    "from_types": ["person"],
                    "to_types": ["select"],
                },
            },
        }

        exported = export_typed_schema(tbox, graph_name="AcmeGraph", vector_dim=1536)
        ddl = exported.schema_ddl
        self.assertIn("CREATE VERTEX Person (", ddl)
        self.assertIn("CREATE VERTEX TMSelect (", ddl)
        self.assertIn("CREATE VERTEX Project (", ddl)
        self.assertIn("age INT", ddl)
        self.assertIn("active BOOL", ddl)
        self.assertIn("tags LIST<STRING>", ddl)
        self.assertIn("created_at DATETIME", ddl)
        self.assertIn("CREATE DIRECTED EDGE WORKS_ON (FROM Person, TO Project,", ddl)
        self.assertIn("DISCRIMINATOR (edge_key STRING)", ddl)
        self.assertIn('WITH REVERSE_EDGE="rev_WORKS_ON";', ddl)
        self.assertIn("CREATE DIRECTED EDGE REL_TO (FROM Person, TO TMSelect,", ddl)
        self.assertIn("CREATE GRAPH AcmeGraph (", ddl)

        # Loading job projection.
        job = exported.loading_job_ddl
        self.assertIn("CREATE LOADING JOB load_tigermem_projection FOR GRAPH AcmeGraph", job)
        self.assertIn("LOAD nodes_file TO VERTEX Person VALUES", job)
        self.assertIn("LOAD edges_file TO EDGE WORKS_ON VALUES", job)
        self.assertIn('USING JSON_FILE="true";', job)

        # Optional TigerVector DDL.
        self.assertIsNotNone(exported.vector_ddl)
        assert exported.vector_ddl is not None
        self.assertIn('DIMENSION=1536, INDEX_TYPE="HNSW", METRIC="COSINE"', exported.vector_ddl)
        self.assertIn("RUN SCHEMA_CHANGE JOB add_tigermem_vectors;", exported.vector_ddl)

        # Combined output includes all sections.
        combined = exported.combined_gsql()
        self.assertIn("CREATE VERTEX Person", combined)
        self.assertIn("CREATE SCHEMA_CHANGE JOB", combined)
        self.assertIn("CREATE LOADING JOB", combined)

    def test_export_to_files(self) -> None:
        class _DummyTBox:
            def to_dict(self) -> dict:
                return {
                    "entities": {"Service": {"properties": {"owner": "string"}}},
                    "relations": {"DEPENDS_ON": {"source": "Service", "target": "Service"}},
                }

        with tempfile.TemporaryDirectory() as tmp:
            paths = export_typed_schema_to_files(_DummyTBox(), tmp, graph_name="SvcGraph", vector_dim=768)
            self.assertEqual(set(paths.keys()), {"schema", "loading_job", "vectors"})
            for p in paths.values():
                self.assertTrue(p.exists())
                self.assertGreater(p.stat().st_size, 50)


if __name__ == "__main__":
    unittest.main()
