"""Tests for the read-only Cypher query guard."""

from __future__ import annotations

import unittest

from tigermem._cypher_guard import assert_read_only_cypher, is_read_only_cypher
from tigermem.errors import ValidationError


class TestCypherGuard(unittest.TestCase):
    def test_allows_basic_read_queries(self) -> None:
        valid = [
            "MATCH (n) RETURN n LIMIT 10",
            "MATCH (a:Entity)-[r:WORKS_AT]->(b:Entity) WHERE a.name = 'Alice' RETURN a, r, b",
            "MATCH (n) RETURN count(n) AS total;",
            "OPTIONAL MATCH (n)-[r]->(m) WITH n, count(r) AS c WHERE c > 1 RETURN n",
            "CALL db.labels() YIELD label RETURN label",
            "CALL db.relationshipTypes()",
            "CALL { MATCH (n:Entity) RETURN n LIMIT 5 } RETURN n",
        ]
        for q in valid:
            with self.subTest(query=q):
                self.assertEqual(assert_read_only_cypher(q), q.strip())
                self.assertTrue(is_read_only_cypher(q))

    def test_ignores_keywords_in_strings_comments_and_backticks(self) -> None:
        valid = [
            "MATCH (n) WHERE n.note = 'DELETE FROM users; DROP TABLE x' RETURN n",
            'MATCH (n) WHERE n.note = "CREATE MERGE SET REMOVE" RETURN n',
            "MATCH (n) WHERE n.quote = 'it''s a DELETE test' RETURN n",
            "MATCH (n) WHERE n.`create` = 1 AND n.`merge` = 2 RETURN n",
            "// CREATE (x:Foo)\nMATCH (n) RETURN n",
            "/* MERGE (a)-[:R]->(b) DELETE a */\nMATCH (n) RETURN n",
            "-- DROP GRAPH test\nMATCH (n) RETURN n",
        ]
        for q in valid:
            with self.subTest(query=q):
                self.assertTrue(is_read_only_cypher(q))

    def test_rejects_mutating_clauses(self) -> None:
        mutating = [
            "CREATE (n:Person {name: 'Bob'})",
            "MATCH (a), (b) MERGE (a)-[:KNOWS]->(b)",
            "MATCH (n) DELETE n",
            "MATCH (n) DETACH DELETE n",
            "MATCH (n) SET n.active = false RETURN n",
            "MATCH (n) REMOVE n.temp RETURN n",
            "DROP INDEX foo",
            "ALTER TABLE bar ADD COLUMN x",
            "LOAD CSV FROM 'file:///tmp/x.csv' AS row RETURN row",
            "MATCH (n) FOREACH (x IN [1,2] | SET n.x = x)",
            "CALL { MATCH (n) DELETE n } RETURN 1",
            "MATCH (n) RETURN n; DELETE n",
        ]
        for q in mutating:
            with self.subTest(query=q):
                self.assertFalse(is_read_only_cypher(q))
                with self.assertRaises(ValidationError) as ctx:
                    assert_read_only_cypher(q)
                self.assertEqual(ctx.exception.code, "read_only_query")

    def test_rejects_write_and_unknown_procedures(self) -> None:
        disallowed = [
            "CALL db.createLabel('X')",
            "CALL apoc.create.node(['Person'], {name: 'A'})",
            "CALL apoc.merge.relationship(a, 'R', {}, {}, b)",
            "CALL apoc.periodic.iterate('MATCH (n) RETURN n', 'DELETE n', {})",
            "CALL gds.pageRank.write('g', {writeProperty: 'pr'})",
            "CALL custom.unknownProc()",
            "CALL",
        ]
        for q in disallowed:
            with self.subTest(query=q):
                with self.assertRaises(ValidationError) as ctx:
                    assert_read_only_cypher(q)
                self.assertEqual(ctx.exception.code, "read_only_query")

    def test_rejects_empty_and_malformed_queries(self) -> None:
        for q in ["", "   ", "/* unterminated comment MATCH (n) RETURN n", "// only comment"]:
            with self.subTest(query=q):
                with self.assertRaises(ValidationError) as ctx:
                    assert_read_only_cypher(q)
                self.assertEqual(ctx.exception.code, "read_only_query")


if __name__ == "__main__":
    unittest.main()
