"""Typed-schema GSQL DDL and loading-job projection exporter for TigerMem.

Projects an active TBox ontology into native typed TigerGraph vertices and
directed edges (with ``DISCRIMINATOR (edge_key STRING)`` for bitemporal history)
so teams can explore TigerMem knowledge graphs in GraphStudio or BI tooling
without adding DDL churn to core SDK writes.
"""

from __future__ import annotations

import re
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

_GSQL_RESERVED = frozenset(
    {
        "ACCUM",
        "ALL",
        "AND",
        "ANY",
        "AS",
        "ASC",
        "BAG",
        "BOOL",
        "BOTH",
        "BREAK",
        "BY",
        "CASE",
        "CATCH",
        "CLEAR",
        "COMPRESS",
        "CONST",
        "CONTINUE",
        "CREATE",
        "DATETIME",
        "DEFAULT",
        "DELETE",
        "DESC",
        "DIRECTED",
        "DISCRIMINATOR",
        "DISTRIBUTED",
        "DO",
        "DOUBLE",
        "DROP",
        "EDGE",
        "ELSE",
        "END",
        "EXCEPTION",
        "FALSE",
        "FILE",
        "FLOAT",
        "FOR",
        "FROM",
        "GLOBAL",
        "GRAPH",
        "GROUP",
        "HAVING",
        "IF",
        "IN",
        "INSERT",
        "INT",
        "INTO",
        "IS",
        "JOB",
        "JSONARRAY",
        "JSONOBJECT",
        "LIMIT",
        "LIST",
        "LOAD",
        "LOADING",
        "MAP",
        "MATCH",
        "NOT",
        "NULL",
        "OFFSET",
        "OR",
        "ORDER",
        "POST",
        "PRIMARY_ID",
        "PRINT",
        "QUERY",
        "REPLACE",
        "RETURN",
        "REVERSE_EDGE",
        "SELECT",
        "SET",
        "SRC",
        "STRING",
        "TAG",
        "TGT",
        "THEN",
        "TO",
        "TRUE",
        "TRY",
        "TUPLE",
        "TYPEDEF",
        "UINT",
        "UNION",
        "USE",
        "VALUES",
        "VERTEX",
        "WHERE",
        "WHILE",
        "WITH",
    }
)

_TYPE_MAP: dict[str, str] = {
    "str": "STRING",
    "string": "STRING",
    "text": "STRING",
    "url": "STRING",
    "email": "STRING",
    "id": "STRING",
    "int": "INT",
    "integer": "INT",
    "long": "INT",
    "float": "DOUBLE",
    "double": "DOUBLE",
    "number": "DOUBLE",
    "decimal": "DOUBLE",
    "bool": "BOOL",
    "boolean": "BOOL",
    "date": "DATETIME",
    "datetime": "DATETIME",
    "timestamp": "DATETIME",
    "list": "LIST<STRING>",
    "array": "LIST<STRING>",
    "set": "SET<STRING>",
    "dict": "STRING",
    "json": "STRING",
    "object": "STRING",
    "any": "STRING",
}


@dataclass(frozen=True)
class ExportedVertexType:
    name: str
    gsql_name: str
    properties: dict[str, str]
    description: str = ""


@dataclass(frozen=True)
class ExportedEdgeType:
    name: str
    gsql_name: str
    from_vertices: tuple[str, ...]
    to_vertices: tuple[str, ...]
    properties: dict[str, str]
    description: str = ""


@dataclass(frozen=True)
class ExportedTGSchema:
    """Generated GSQL schema DDL and loading job bundle."""

    graph_name: str
    schema_ddl: str
    loading_job_ddl: str
    vector_ddl: str | None = None
    vertices: tuple[ExportedVertexType, ...] = field(default_factory=tuple)
    edges: tuple[ExportedEdgeType, ...] = field(default_factory=tuple)

    def combined_gsql(self) -> str:
        parts = [self.schema_ddl.rstrip()]
        if self.vector_ddl:
            parts.append(self.vector_ddl.rstrip())
        parts.append(self.loading_job_ddl.rstrip())
        return "\n\n".join(parts) + "\n"


def _sanitize_ident(raw: str, *, prefix: str = "TM_", upper: bool = False) -> str:
    cleaned = re.sub(r"[^A-Za-z0-9_]+", "_", raw.strip()).strip("_")
    if not cleaned:
        cleaned = "Type"
    if cleaned[0].isdigit():
        cleaned = f"{prefix}{cleaned}"
    if upper:
        cleaned = cleaned.upper()
    if cleaned.upper() in _GSQL_RESERVED:
        cleaned = f"{prefix}{cleaned}"
    return cleaned


def _pascal_name(raw: str) -> str:
    parts = [p for p in re.split(r"[^A-Za-z0-9]+", raw.strip()) if p]
    if not parts:
        return "TMType"
    joined = "".join(p[:1].upper() + p[1:] for p in parts)
    if joined[0].isdigit():
        joined = f"TM{joined}"
    if joined.upper() in _GSQL_RESERVED:
        joined = f"TM{joined}"
    return joined


def map_property_type(raw_type: Any) -> str:
    """Map an ontology property type annotation to a TigerGraph GSQL type."""
    if isinstance(raw_type, str):
        key = raw_type.strip().lower()
        if key in _TYPE_MAP:
            return _TYPE_MAP[key]
        if key.startswith("list<") or key.startswith("set<") or key.startswith("map<"):
            return key.upper()
        return "STRING"
    if isinstance(raw_type, Mapping):
        inner = raw_type.get("type") or raw_type.get("kind") or "string"
        return map_property_type(inner)
    return "STRING"


def _as_mapping(obj: Any) -> Mapping[str, Any]:
    if isinstance(obj, Mapping):
        return obj
    if hasattr(obj, "model_dump") and callable(obj.model_dump):
        dumped = obj.model_dump()
        if isinstance(dumped, Mapping):
            return dumped
    if hasattr(obj, "to_dict") and callable(obj.to_dict):
        dumped = obj.to_dict()
        if isinstance(dumped, Mapping):
            return dumped
    if hasattr(obj, "__dict__"):
        return {k: v for k, v in vars(obj).items() if not k.startswith("_")}
    raise TypeError(f"Unsupported TBox ontology object: {type(obj).__name__}")


def _extract_properties(spec: Any) -> dict[str, str]:
    props_out: dict[str, str] = {}
    if not spec:
        return props_out
    if isinstance(spec, Mapping):
        raw_props = spec.get("properties") or spec.get("attributes") or spec.get("fields") or {}
    else:
        raw_props = getattr(spec, "properties", None) or getattr(spec, "attributes", None) or {}
    if isinstance(raw_props, Mapping):
        for pname, ptype in sorted(raw_props.items()):
            safe_prop = _sanitize_ident(str(pname), prefix="prop_")
            props_out[safe_prop] = map_property_type(ptype)
    elif isinstance(raw_props, Sequence) and not isinstance(raw_props, (str, bytes)):
        for item in raw_props:
            if isinstance(item, Mapping) and "name" in item:
                safe_prop = _sanitize_ident(str(item["name"]), prefix="prop_")
                props_out[safe_prop] = map_property_type(item.get("type", "string"))
            else:
                safe_prop = _sanitize_ident(str(item), prefix="prop_")
                props_out[safe_prop] = "STRING"
    return props_out


def _extract_endpoints(spec: Any, keys: Sequence[str], default: tuple[str, ...]) -> tuple[str, ...]:
    value: Any = None
    if isinstance(spec, Mapping):
        for key in keys:
            if key in spec and spec[key] is not None:
                value = spec[key]
                break
    else:
        for key in keys:
            attr = getattr(spec, key, None)
            if attr is not None:
                value = attr
                break
    if value is None:
        return default
    if isinstance(value, str):
        return (value,) if value.strip() else default
    if isinstance(value, Sequence):
        cleaned = tuple(str(v) for v in value if str(v).strip())
        return cleaned or default
    return default


def _extract_description(spec: Any) -> str:
    if isinstance(spec, Mapping):
        return str(spec.get("description") or spec.get("definition") or "")
    return str(getattr(spec, "description", None) or getattr(spec, "definition", None) or "")


def _vertex_ddl_lines(v: ExportedVertexType) -> list[str]:
    lines: list[str] = []
    if v.description:
        lines.append(f"// {v.description}")
    attrs = [
        "  PRIMARY_ID node_id STRING",
        "  ns STRING",
        "  name STRING",
        "  aliases LIST<STRING>",
        "  doc STRING",
    ]
    for pname, ptype in sorted(v.properties.items()):
        if pname in {"node_id", "ns", "name", "aliases", "doc"}:
            continue
        attrs.append(f"  {pname} {ptype}")
    lines.append(f"CREATE VERTEX {v.gsql_name} (")
    lines.append(",\n".join(attrs))
    lines.append(') WITH primary_id_as_attribute="true";')
    lines.append("")
    return lines


def _edge_ddl_lines(e: ExportedEdgeType, *, include_reverse_edges: bool) -> list[str]:
    lines: list[str] = []
    if e.description:
        lines.append(f"// {e.description}")
    edge_attrs = [
        "  DISCRIMINATOR (edge_key STRING)",
        "  ns STRING",
        "  edge_id STRING",
        "  revision INT",
        "  is_current BOOL",
        "  valid_from STRING",
        "  valid_to STRING",
        "  known_at STRING",
        "  doc STRING",
    ]
    reserved_edge_props = {
        "edge_key",
        "ns",
        "edge_id",
        "revision",
        "is_current",
        "valid_from",
        "valid_to",
        "known_at",
        "doc",
    }
    for pname, ptype in sorted(e.properties.items()):
        if pname in reserved_edge_props:
            continue
        edge_attrs.append(f"  {pname} {ptype}")

    pairs = [f"FROM {fv}, TO {tv}" for fv in e.from_vertices for tv in e.to_vertices]
    if len(pairs) == 1:
        header = f"CREATE DIRECTED EDGE {e.gsql_name} ({pairs[0]},"
    else:
        joined_pairs = " | ".join(pairs)
        header = f"CREATE DIRECTED EDGE {e.gsql_name} ({joined_pairs},"

    lines.append(header)
    lines.append(",\n".join(edge_attrs))
    if include_reverse_edges:
        lines.append(f') WITH REVERSE_EDGE="rev_{e.gsql_name}";')
    else:
        lines.append(");")
    lines.append("")
    return lines


def _vector_ddl(
    safe_graph: str,
    vertices_sorted: Sequence[ExportedVertexType],
    vector_dim: int | None,
) -> str | None:
    if vector_dim is None:
        return None
    if vector_dim <= 0:
        raise ValueError("vector_dim must be a positive integer.")
    vec_lines = [
        f"// Opt-in TigerVector HNSW index definitions (dimension={vector_dim}).",
        f"USE GRAPH {safe_graph}",
        "BEGIN",
        f"CREATE SCHEMA_CHANGE JOB add_tigermem_vectors FOR GRAPH {safe_graph} {{",
    ]
    for v in vertices_sorted:
        vec_lines.append(
            f"  ALTER VERTEX {v.gsql_name} ADD EMBEDDING embedding "
            f'(DIMENSION={vector_dim}, INDEX_TYPE="HNSW", METRIC="COSINE");'
        )
    vec_lines.append("}")
    vec_lines.append("END")
    vec_lines.append("RUN SCHEMA_CHANGE JOB add_tigermem_vectors;")
    return "\n".join(vec_lines)


def _edge_load_lines(e: ExportedEdgeType) -> list[str]:
    lines: list[str] = []
    for fv in e.from_vertices:
        for tv in e.to_vertices:
            lines.append(
                f'  LOAD edges_file TO EDGE {e.gsql_name} VALUES ($"from_id" {fv}, $"to_id" {tv}, '
                f'$"edge_key", $"ns", $"edge_id", $"revision", $"is_current", '
                f'$"valid_from", $"valid_to", $"known_at", $"doc") '
                f'WHERE $"edge_type" == "{e.name}" AND $"from_type" == "{fv}" AND $"to_type" == "{tv}" '
                f'USING JSON_FILE="true";'
            )
    return lines


def export_typed_schema(
    tbox: Any,
    *,
    graph_name: str = "TigerMemTyped",
    job_name: str = "load_tigermem_projection",
    vector_dim: int | None = None,
    include_reverse_edges: bool = True,
) -> ExportedTGSchema:
    """Export a TBox ontology into native typed TigerGraph GSQL DDL + loading job.

    Parameters
    ----------
    tbox:
        Ontology dict, dataclass, or Pydantic model containing ``entity_types``
        (or ``entities`` / ``types``) and ``relation_types`` (or ``relations``).
    graph_name:
        Target TigerGraph graph name for the projected typed schema.
    job_name:
        GSQL loading job name for importing projected ``TMNode``/``TMEdge`` CSV/JSON.
    vector_dim:
        Optional embedding dimension; when supplied, emits an opt-in
        ``ALTER VERTEX`` TigerVector HNSW snippet.
    include_reverse_edges:
        When True, attaches ``WITH REVERSE_EDGE="rev_<EDGE>"`` on directed edges.
    """
    safe_graph = _sanitize_ident(graph_name, prefix="G_")
    safe_job = _sanitize_ident(job_name, prefix="job_")
    data = _as_mapping(tbox)

    raw_entities = data.get("entity_types") or data.get("entities") or data.get("node_types") or {}
    raw_relations = data.get("relation_types") or data.get("relations") or data.get("edge_types") or {}

    entity_map: dict[str, ExportedVertexType] = {}
    if isinstance(raw_entities, Mapping):
        items = sorted(raw_entities.items(), key=lambda kv: str(kv[0]))
    elif isinstance(raw_entities, Sequence):
        items = [(str(_as_mapping(e).get("name", f"Entity{i}")), e) for i, e in enumerate(raw_entities)]
    else:
        items = []

    for name, spec in items:
        name_str = str(name)
        gsql_name = _pascal_name(name_str)
        entity_map[name_str] = ExportedVertexType(
            name=name_str,
            gsql_name=gsql_name,
            properties=_extract_properties(spec),
            description=_extract_description(spec),
        )

    # Always include a generic fallback vertex when relations reference untyped endpoints.
    fallback_vertex = ExportedVertexType(name="*", gsql_name="TMEntity", properties={})
    all_vertex_names = sorted(v.gsql_name for v in entity_map.values())
    if not all_vertex_names:
        all_vertex_names = [fallback_vertex.gsql_name]

    def resolve_vertex(raw_name: str) -> str:
        if raw_name in entity_map:
            return entity_map[raw_name].gsql_name
        candidate = _pascal_name(raw_name)
        if candidate not in all_vertex_names:
            entity_map[raw_name] = ExportedVertexType(
                name=raw_name,
                gsql_name=candidate,
                properties={},
                description=f"Auto-projected endpoint vertex for {raw_name}",
            )
            all_vertex_names.append(candidate)
        return candidate

    edge_list: list[ExportedEdgeType] = []
    if isinstance(raw_relations, Mapping):
        rel_items = sorted(raw_relations.items(), key=lambda kv: str(kv[0]))
    elif isinstance(raw_relations, Sequence):
        rel_items = [(str(_as_mapping(r).get("name", f"REL_{i}")), r) for i, r in enumerate(raw_relations)]
    else:
        rel_items = []

    for rel_name, spec in rel_items:
        rel_str = str(rel_name)
        gsql_edge = _sanitize_ident(rel_str, prefix="REL_", upper=True)
        from_raw = _extract_endpoints(spec, ("from_types", "from_type", "source", "sources", "domain"), ("*",))
        to_raw = _extract_endpoints(spec, ("to_types", "to_type", "target", "targets", "range"), ("*",))

        from_verts = tuple(all_vertex_names if r == "*" else [resolve_vertex(r)] for r in from_raw)
        flat_from = tuple(dict.fromkeys(v for group in from_verts for v in group))

        to_verts = tuple(all_vertex_names if r == "*" else [resolve_vertex(r)] for r in to_raw)
        flat_to = tuple(dict.fromkeys(v for group in to_verts for v in group))

        edge_list.append(
            ExportedEdgeType(
                name=rel_str,
                gsql_name=gsql_edge,
                from_vertices=flat_from,
                to_vertices=flat_to,
                properties=_extract_properties(spec),
                description=_extract_description(spec),
            )
        )

    vertices_sorted = tuple(sorted(entity_map.values(), key=lambda v: v.gsql_name))
    if not vertices_sorted:
        vertices_sorted = (fallback_vertex,)

    # Build schema DDL.
    ddl_lines: list[str] = [
        f"// Generated by TigerMem typed-schema exporter for graph '{safe_graph}'.",
        "// Projection target for GraphStudio / BI exploration; core SDK writes stay on TMNode/TMEdge.",
        "",
    ]

    for v in vertices_sorted:
        ddl_lines.extend(_vertex_ddl_lines(v))

    for e in edge_list:
        ddl_lines.extend(_edge_ddl_lines(e, include_reverse_edges=include_reverse_edges))

    graph_members = [v.gsql_name for v in vertices_sorted] + [e.gsql_name for e in edge_list]
    ddl_lines.append(f"CREATE GRAPH {safe_graph} ({', '.join(graph_members)});")

    # Build optional TigerVector DDL.
    vector_ddl = _vector_ddl(safe_graph, vertices_sorted, vector_dim)

    # Build loading job projection DDL.
    job_lines: list[str] = [
        f"// Loading job projecting generic TMNode/TMEdge JSONL/CSV exports into '{safe_graph}'.",
        f"USE GRAPH {safe_graph}",
        f"CREATE LOADING JOB {safe_job} FOR GRAPH {safe_graph} {{",
        "  DEFINE FILENAME nodes_file;",
        "  DEFINE FILENAME edges_file;",
    ]
    for v in vertices_sorted:
        job_lines.append(
            f'  LOAD nodes_file TO VERTEX {v.gsql_name} VALUES ($"node_id", $"ns", $"name", $"aliases", $"doc") '
            f'WHERE $"entity_type" == "{v.name}" USING JSON_FILE="true";'
        )
    for e in edge_list:
        job_lines.extend(_edge_load_lines(e))
    job_lines.append("}")
    loading_job_ddl = "\n".join(job_lines)

    return ExportedTGSchema(
        graph_name=safe_graph,
        schema_ddl="\n".join(ddl_lines),
        loading_job_ddl=loading_job_ddl,
        vector_ddl=vector_ddl,
        vertices=vertices_sorted,
        edges=tuple(edge_list),
    )


def export_typed_schema_to_files(
    tbox: Any,
    output_dir: str | Path,
    *,
    graph_name: str = "TigerMemTyped",
    job_name: str = "load_tigermem_projection",
    vector_dim: int | None = None,
) -> dict[str, Path]:
    """Write typed schema DDL and loading job files into ``output_dir``."""
    out = Path(output_dir)
    out.mkdir(parents=True, exist_ok=True)
    exported = export_typed_schema(
        tbox,
        graph_name=graph_name,
        job_name=job_name,
        vector_dim=vector_dim,
    )
    paths: dict[str, Path] = {}
    schema_path = out / f"{exported.graph_name.lower()}_schema.gsql"
    schema_path.write_text(exported.schema_ddl + "\n", encoding="utf-8")
    paths["schema"] = schema_path

    loading_path = out / f"{exported.graph_name.lower()}_loading_job.gsql"
    loading_path.write_text(exported.loading_job_ddl + "\n", encoding="utf-8")
    paths["loading_job"] = loading_path

    if exported.vector_ddl:
        vec_path = out / f"{exported.graph_name.lower()}_vectors.gsql"
        vec_path.write_text(exported.vector_ddl + "\n", encoding="utf-8")
        paths["vectors"] = vec_path

    return paths
