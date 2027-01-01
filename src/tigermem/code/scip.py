"""Optional SCIP (Source Code Intelligence Protocol) index loader for TigerMem.

Supports:
- Native JSON SCIP indexes (zero optional dependencies required).
- Optional binary protobuf ``.scip`` indexes when ``protobuf`` (and generated
  ``scip_pb2`` bindings) are installed; raises a clear ``missing_package`` error
  otherwise.
"""

from __future__ import annotations

import importlib
import json
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Mapping, Sequence

from .parser import CodeEdge, CodeFileIndex, CodeParseError, CodeSymbol

# SCIP SymbolRole bitmask flags (from official SCIP proto spec).
ROLE_DEFINITION = 0x1
ROLE_IMPORT = 0x2
ROLE_WRITE_ACCESS = 0x4
ROLE_READ_ACCESS = 0x8
ROLE_TEST = 0x20


@dataclass
class ScipIndexData:
    """Normalized SCIP index loaded from JSON or protobuf."""

    tool_name: str = ""
    tool_version: str = ""
    project_root: str = ""
    files: dict[str, CodeFileIndex] = field(default_factory=dict)
    symbol_count: int = 0
    edge_count: int = 0


def _short_symbol_name(scip_symbol: str) -> str:
    """Extract a readable symbol name from a SCIP symbol string."""
    if not scip_symbol:
        return ""
    if scip_symbol.startswith("local "):
        return scip_symbol.replace(" ", "_")
    # Typical format: "scip-python python pkg 1.0 mod/Class#method()."
    tail = scip_symbol.rstrip(".()").split("/")[-1]
    for sep in ("#", "."):
        if sep in tail:
            parts = [p for p in tail.split(sep) if p]
            if parts:
                tail = parts[-1]
    return tail.rstrip("()") or scip_symbol


def _symbol_kind_from_scip(raw_kind: Any, name: str) -> str:
    if isinstance(raw_kind, str):
        lower = raw_kind.lower()
        if "class" in lower or "struct" in lower:
            return "class"
        if "interface" in lower or "trait" in lower:
            return "interface"
        if "method" in lower:
            return "method"
        if "type" in lower:
            return "type"
        if "function" in lower:
            return "function"
    if isinstance(raw_kind, int):
        # Subset of SCIP SymbolInformation.Kind enum numbers.
        if raw_kind in {7, 49}:  # Class, Struct
            return "class"
        if raw_kind in {21, 53}:  # Interface, Trait
            return "interface"
        if raw_kind in {26, 9}:  # Method, Constructor
            return "method"
        if raw_kind in {17, 66}:  # Function, Macro
            return "function"
    return "class" if name[:1].isupper() else "function"


def _parse_range_line(raw_range: Sequence[int] | None) -> int:
    if not raw_range:
        return 1
    return int(raw_range[0]) + 1


def load_scip_dict(data: Mapping[str, Any]) -> ScipIndexData:
    """Convert a parsed SCIP JSON document mapping into ``ScipIndexData``."""
    meta = data.get("metadata") or {}
    tool_info = meta.get("tool_info") or meta.get("toolInfo") or {}

    index = ScipIndexData(
        tool_name=str(tool_info.get("name", "")),
        tool_version=str(tool_info.get("version", "")),
        project_root=str(meta.get("project_root") or meta.get("projectRoot") or ""),
    )

    documents = data.get("documents") or []
    def_owners: dict[str, str] = {}

    # First pass: collect definitions across all documents for cross-file resolution.
    for doc in documents:
        if not isinstance(doc, Mapping):
            continue
        rel_path = str(doc.get("relative_path") or doc.get("relativePath") or "").replace("\\", "/")
        if not rel_path:
            continue
        language = str(doc.get("language") or "unknown").lower()
        file_idx = CodeFileIndex(file_path=rel_path, language=language, parser="scip")
        index.files[rel_path] = file_idx

        sym_info_map: dict[str, Mapping[str, Any]] = {}
        for info in doc.get("symbols") or []:
            if isinstance(info, Mapping) and info.get("symbol"):
                sym_info_map[str(info["symbol"])] = info

        seen_defs: set[str] = set()
        for occ in doc.get("occurrences") or []:
            if not isinstance(occ, Mapping):
                continue
            scip_sym = str(occ.get("symbol") or "")
            if not scip_sym:
                continue
            roles = int(occ.get("symbol_roles") or occ.get("symbolRoles") or 0)
            if roles & ROLE_DEFINITION:
                line = _parse_range_line(occ.get("range"))
                short = _short_symbol_name(scip_sym)
                info = sym_info_map.get(scip_sym, {})
                kind = _symbol_kind_from_scip(info.get("kind"), short)
                sym_id = f"sym:{rel_path}::{short}"
                def_owners[scip_sym] = sym_id
                if sym_id not in seen_defs:
                    seen_defs.add(sym_id)
                    file_idx.symbols.append(
                        CodeSymbol(
                            symbol_id=sym_id,
                            name=short,
                            kind=kind,
                            file_path=rel_path,
                            line=line,
                            end_line=line,
                            is_test=bool(roles & ROLE_TEST),
                            language=language,
                        )
                    )
                    index.symbol_count += 1

    # Second pass: resolve references, imports, and relationships into edges.
    for doc in documents:
        if not isinstance(doc, Mapping):
            continue
        rel_path = str(doc.get("relative_path") or doc.get("relativePath") or "").replace("\\", "/")
        if rel_path not in index.files:
            continue
        file_idx = index.files[rel_path]
        file_node_id = f"file:{rel_path}"

        for info in doc.get("symbols") or []:
            if not isinstance(info, Mapping):
                continue
            src_sym = str(info.get("symbol") or "")
            src_id = def_owners.get(src_sym, file_node_id)
            for rel in info.get("relationships") or []:
                if not isinstance(rel, Mapping):
                    continue
                target_sym = str(rel.get("symbol") or "")
                if not target_sym:
                    continue
                target_id = def_owners.get(target_sym)
                edge_type = "EXTENDS" if (rel.get("is_implementation") or rel.get("isImplementation")) else "REFERENCES"
                file_idx.edges.append(
                    CodeEdge(
                        from_id=src_id,
                        edge_type=edge_type,
                        to_name=_short_symbol_name(target_sym),
                        to_id=target_id,
                        file_path=rel_path,
                        line=1,
                    )
                )
                index.edge_count += 1

        for occ in doc.get("occurrences") or []:
            if not isinstance(occ, Mapping):
                continue
            scip_sym = str(occ.get("symbol") or "")
            if not scip_sym:
                continue
            roles = int(occ.get("symbol_roles") or occ.get("symbolRoles") or 0)
            if roles & ROLE_DEFINITION:
                continue
            line = _parse_range_line(occ.get("range"))
            target_id = def_owners.get(scip_sym)
            short = _short_symbol_name(scip_sym)
            if roles & ROLE_IMPORT:
                file_idx.imports.append(short)
                edge_type = "IMPORTS"
            else:
                edge_type = "REFERENCES"
            file_idx.edges.append(
                CodeEdge(
                    from_id=file_node_id,
                    edge_type=edge_type,
                    to_name=short,
                    to_id=target_id,
                    file_path=rel_path,
                    line=line,
                )
            )
            index.edge_count += 1

        file_idx.imports = sorted(dict.fromkeys(file_idx.imports))

    return index


def load_scip_json(path: str | Path) -> ScipIndexData:
    """Load a SCIP index exported as JSON."""
    data = json.loads(Path(path).read_text(encoding="utf-8"))
    if not isinstance(data, Mapping):
        raise CodeParseError(
            "SCIP JSON index must be a JSON object.",
            code="invalid_scip_index",
            hint="Expected a SCIP JSON object containing 'metadata' and 'documents' arrays.",
        )
    return load_scip_dict(data)


def load_scip_protobuf(path: str | Path) -> ScipIndexData:
    """Load a binary protobuf ``.scip`` index using optional ``protobuf`` + ``scip_pb2``."""
    try:
        importlib.import_module("google.protobuf")
        json_format = importlib.import_module("google.protobuf.json_format")
    except ImportError as exc:
        raise CodeParseError(
            "Optional package 'protobuf' is required to load binary .scip indexes.",
            code="missing_package",
            hint="Install protobuf (pip install protobuf) or export the SCIP index as JSON.",
        ) from exc

    try:
        scip_pb2 = importlib.import_module("scip_pb2")
    except ImportError as exc:
        raise CodeParseError(
            "Generated SCIP protobuf module 'scip_pb2' is not installed.",
            code="missing_package",
            hint=(
                "Generate scip_pb2.py from scip.proto or load a SCIP JSON index via load_scip_json()."
            ),
        ) from exc

    raw_bytes = Path(path).read_bytes()
    msg = scip_pb2.Index()
    msg.ParseFromString(raw_bytes)
    as_dict = json_format.MessageToDict(msg, preserving_proto_field_name=True)
    return load_scip_dict(as_dict)


def load_scip_index(path: str | Path) -> ScipIndexData:
    """Auto-dispatch SCIP loader based on file extension (``.json`` vs ``.scip``)."""
    target = Path(path)
    if target.suffix.lower() == ".json":
        return load_scip_json(target)
    return load_scip_protobuf(target)
