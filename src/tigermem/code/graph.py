"""Code graph builder and query engine for TigerMem.

Implements:
- ``index_code``: incremental repository code indexer with workspace containment
- ``code_impact``: multi-hop upstream/downstream/both impact traversal (with
  optional TigerGraph GSQL ``tm_impact`` accelerator delegation + automatic SDK fallback)
- ``code_unused``: dead / unreferenced symbol detector
- ``code_endpoints``: HTTP/RPC endpoint extractor & listing
- ``at_commit``: git commit snapshot indexing via ``git ls-tree`` / ``git show``
"""

from __future__ import annotations

import os
import subprocess
from collections import deque
from collections.abc import Callable, Mapping, Sequence
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Any

from ..sync import DEFAULT_EXCLUDES, PathContainmentError, _matches_any, resolve_within_workspace
from .parser import (
    CodeEdge,
    CodeEndpoint,
    CodeFileIndex,
    CodeParseError,
    CodeSymbol,
    detect_language,
    parse_file,
)
from .scip import ScipIndexData

IMPACT_EDGE_TYPES = frozenset(
    {"CALLS", "IMPORTS", "CONSTRUCTS", "REFERENCES", "EXTENDS", "IMPLEMENTS", "EXPOSES", "TESTS"}
)


@dataclass(frozen=True)
class ImpactItem:
    symbol_id: str
    name: str
    kind: str
    file_path: str
    depth: int
    via_edge_type: str
    via_from: str


@dataclass
class ImpactResult:
    root_id: str
    direction: str
    max_depth: int
    engine: str  # "gsql" | "sdk"
    impacted: list[ImpactItem] = field(default_factory=list)
    fallback_reason: str | None = None

    def to_dict(self) -> dict[str, Any]:
        return {
            "root_id": self.root_id,
            "direction": self.direction,
            "max_depth": self.max_depth,
            "engine": self.engine,
            "fallback_reason": self.fallback_reason,
            "impacted": [asdict(item) for item in self.impacted],
        }


@dataclass
class CodeGraph:
    """In-memory code graph supporting indexing, impact analysis, unused symbols, and endpoints."""

    root: str
    commit: str | None = None
    files: dict[str, CodeFileIndex] = field(default_factory=dict)
    symbols: dict[str, CodeSymbol] = field(default_factory=dict)
    edges: list[CodeEdge] = field(default_factory=list)
    endpoints: list[CodeEndpoint] = field(default_factory=list)
    skipped_files: list[str] = field(default_factory=list)
    errors: list[dict[str, str]] = field(default_factory=list)

    # Resolved adjacency maps built by rebuild_indexes()
    _out_adj: dict[str, list[tuple[str, str]]] = field(default_factory=dict, repr=False)
    _in_adj: dict[str, list[tuple[str, str]]] = field(default_factory=dict, repr=False)
    _name_to_ids: dict[str, list[str]] = field(default_factory=dict, repr=False)

    def rebuild_indexes(self) -> None:
        self.symbols = {}
        self.edges = []
        self.endpoints = []
        self._name_to_ids = {}
        self._out_adj = {}
        self._in_adj = {}

        for fidx in self.files.values():
            for sym in fidx.symbols:
                self.symbols[sym.symbol_id] = sym
                self._name_to_ids.setdefault(sym.name, []).append(sym.symbol_id)
                if sym.parent and sym.parent in self.symbols:
                    qname = f"{self.symbols[sym.parent].name}.{sym.name}"
                    self._name_to_ids.setdefault(qname, []).append(sym.symbol_id)
            self.endpoints.extend(fidx.endpoints)

        # Second pass resolves target names to symbol IDs when unambiguous or local.
        for fidx in self.files.values():
            local_by_name = {s.name: s.symbol_id for s in fidx.symbols}
            for edge in fidx.edges:
                target_id = edge.to_id
                if target_id is None:
                    leaf = edge.to_name.split(".")[-1]
                    if edge.to_name in local_by_name:
                        target_id = local_by_name[edge.to_name]
                    elif leaf in local_by_name:
                        target_id = local_by_name[leaf]
                    else:
                        candidates = self._name_to_ids.get(leaf, [])
                        if len(candidates) == 1:
                            target_id = candidates[0]
                        elif len(candidates) > 1:
                            # Prefer same-module or deterministic sorted match.
                            target_id = sorted(candidates)[0]

                resolved_edge = (
                    edge
                    if target_id == edge.to_id
                    else CodeEdge(
                        from_id=edge.from_id,
                        edge_type=edge.edge_type,
                        to_name=edge.to_name,
                        to_id=target_id,
                        file_path=edge.file_path,
                        line=edge.line,
                    )
                )
                self.edges.append(resolved_edge)

                if target_id is not None:
                    self._out_adj.setdefault(resolved_edge.from_id, []).append((target_id, resolved_edge.edge_type))
                    self._in_adj.setdefault(target_id, []).append((resolved_edge.from_id, resolved_edge.edge_type))

    def merge_scip(self, scip_data: ScipIndexData) -> None:
        """Merge cross-file SCIP index records into this graph for higher precision."""
        for rel_path, fidx in scip_data.files.items():
            existing = self.files.get(rel_path)
            if existing is None:
                self.files[rel_path] = fidx
            else:
                known_syms = {s.symbol_id for s in existing.symbols}
                for sym in fidx.symbols:
                    if sym.symbol_id not in known_syms:
                        existing.symbols.append(sym)
                        known_syms.add(sym.symbol_id)
                existing.edges.extend(fidx.edges)
                existing.imports = sorted(dict.fromkeys(existing.imports + fidx.imports))
        self.rebuild_indexes()

    def resolve_symbol_id(self, identifier: str) -> str | None:
        if identifier in self.symbols or identifier.startswith("endpoint:") or identifier.startswith("file:"):
            return identifier
        matches = self._name_to_ids.get(identifier)
        if matches:
            return sorted(matches)[0]
        return None

    def summary(self) -> dict[str, Any]:
        return {
            "root": self.root,
            "commit": self.commit,
            "files": len(self.files),
            "symbols": len(self.symbols),
            "edges": len(self.edges),
            "endpoints": len(self.endpoints),
            "skipped_files": len(self.skipped_files),
            "errors": len(self.errors),
        }

    def to_graph_facts(self) -> dict[str, list[dict[str, Any]]]:
        """Convert code graph into TigerMem ``insert.facts``-compatible entities & relations."""
        entities: list[dict[str, Any]] = []
        relations: list[dict[str, Any]] = []
        for sym in sorted(self.symbols.values(), key=lambda s: s.symbol_id):
            entities.append(
                {
                    "id": sym.symbol_id,
                    "type": "CodeSymbol",
                    "name": sym.name,
                    "properties": {
                        "kind": sym.kind,
                        "file_path": sym.file_path,
                        "line": sym.line,
                        "end_line": sym.end_line,
                        "is_test": sym.is_test,
                        "is_exported": sym.is_exported,
                        "language": sym.language,
                        "signature": sym.signature or "",
                    },
                }
            )
        for ep in sorted(self.endpoints, key=lambda e: e.endpoint_id):
            entities.append(
                {
                    "id": ep.endpoint_id,
                    "type": "Endpoint",
                    "name": f"{ep.method} {ep.path}",
                    "properties": {
                        "method": ep.method,
                        "path": ep.path,
                        "handler_id": ep.handler_id,
                        "file_path": ep.file_path,
                        "line": ep.line,
                    },
                }
            )
        for edge in self.edges:
            if edge.to_id is not None:
                relations.append(
                    {
                        "from_entity": edge.from_id,
                        "type": edge.edge_type,
                        "to_entity": edge.to_id,
                        "properties": {
                            "file_path": edge.file_path,
                            "line": edge.line,
                        },
                    }
                )
        return {"entities": entities, "relations": relations}


def index_code(
    root: str | Path,
    *,
    exclude_globs: Sequence[str] = DEFAULT_EXCLUDES,
    workspace_root: str | Path | None = None,
    languages: Sequence[str] | None = None,
    skip_unavailable_parsers: bool = True,
) -> CodeGraph:
    """Index all supported source files under ``root`` into a :class:`CodeGraph`."""
    if workspace_root is not None:
        ws_root = Path(workspace_root).resolve(strict=False)
        target = resolve_within_workspace(root, ws_root, field="root")
    else:
        target = Path(root).resolve(strict=True)
        ws_root = target

    if not target.is_dir():
        raise NotADirectoryError(f"Code root is not a directory: {target}")

    allowed_langs = {lang.lower() for lang in languages} if languages else None
    graph = CodeGraph(root=str(target))

    for dirpath, dirnames, filenames in os.walk(target, followlinks=False):
        cur_dir = Path(dirpath)
        dirnames[:] = sorted(
            d for d in dirnames if not _matches_any((cur_dir / d).relative_to(target).as_posix(), exclude_globs)
        )
        for fname in sorted(filenames):
            fpath = cur_dir / fname
            rel_posix = fpath.relative_to(target).as_posix()
            if _matches_any(rel_posix, exclude_globs):
                continue

            spec = detect_language(fpath)
            if spec is None:
                continue
            if allowed_langs is not None and spec.name not in allowed_langs:
                continue

            try:
                resolved = resolve_within_workspace(fpath, ws_root, field="file")
            except PathContainmentError:
                graph.skipped_files.append(rel_posix)
                continue

            if not resolved.is_file():
                continue

            try:
                fidx = parse_file(resolved, rel_path=rel_posix, language=spec.name)
            except CodeParseError as exc:
                if exc.code == "missing_package" and skip_unavailable_parsers:
                    graph.skipped_files.append(rel_posix)
                    continue
                graph.errors.append({"path": rel_posix, "code": exc.code, "error": str(exc)})
                continue

            graph.files[rel_posix] = fidx

    graph.rebuild_indexes()
    return graph


def code_impact(
    graph: CodeGraph,
    symbol: str,
    *,
    direction: str = "downstream",
    max_depth: int = 4,
    max_nodes: int = 500,
    edge_types: Sequence[str] | None = None,
    gsql_runner: Callable[..., Mapping[str, Any]] | None = None,
    ns: str = "default",
) -> ImpactResult:
    """Compute multi-hop upstream/downstream/both impact for ``symbol``.

    When ``gsql_runner`` is provided, attempts the TigerGraph Savanna MPP
    ``tm_impact`` query first and automatically falls back to SDK BFS traversal
    if the query is not installed or unavailable.
    """
    if direction not in {"upstream", "downstream", "both"}:
        raise ValueError(f"Invalid direction '{direction}'; expected 'upstream', 'downstream', or 'both'.")
    if max_depth < 0:
        raise ValueError("max_depth must be >= 0.")

    root_id = graph.resolve_symbol_id(symbol) or symbol
    allowed_edges = frozenset(et.upper() for et in edge_types) if edge_types else IMPACT_EDGE_TYPES

    fallback_reason: str | None = None
    if gsql_runner is not None:
        try:
            payload = gsql_runner(
                "tm_impact",
                {
                    "ns_val": ns,
                    "root_id": root_id,
                    "direction": direction,
                    "max_depth": max_depth,
                    "max_nodes": max_nodes,
                    "edge_types": sorted(allowed_edges),
                },
            )
            raw_items = payload.get("impacted") if isinstance(payload, Mapping) else None
            if isinstance(raw_items, list):
                items: list[ImpactItem] = []
                for entry in raw_items:
                    if not isinstance(entry, Mapping):
                        continue
                    nid = str(entry.get("node_id", ""))
                    sym_obj = graph.symbols.get(nid)
                    items.append(
                        ImpactItem(
                            symbol_id=nid,
                            name=sym_obj.name if sym_obj else nid,
                            kind=sym_obj.kind if sym_obj else str(entry.get("label", "unknown")),
                            file_path=sym_obj.file_path if sym_obj else "",
                            depth=int(entry.get("depth", 0)),
                            via_edge_type=str(entry.get("via_edge_type", "")),
                            via_from=str(entry.get("via_from", "")),
                        )
                    )
                return ImpactResult(
                    root_id=root_id,
                    direction=direction,
                    max_depth=max_depth,
                    engine="gsql",
                    impacted=items,
                )
        except Exception as exc:
            fallback_reason = str(exc)

    # SDK BFS fallback (also the primary offline engine).
    visited: set[str] = {root_id}
    queue: deque[tuple[str, int]] = deque([(root_id, 0)])
    impacted: list[ImpactItem] = []

    while queue and len(impacted) < max_nodes:
        current, depth = queue.popleft()
        if depth >= max_depth:
            continue

        neighbors: list[tuple[str, str]] = []
        if direction in {"downstream", "both"}:
            neighbors.extend(graph._out_adj.get(current, ()))
        if direction in {"upstream", "both"}:
            neighbors.extend(graph._in_adj.get(current, ()))

        for nxt, etype in neighbors:
            if etype not in allowed_edges or nxt in visited:
                continue
            visited.add(nxt)
            sym_obj = graph.symbols.get(nxt)
            impacted.append(
                ImpactItem(
                    symbol_id=nxt,
                    name=sym_obj.name if sym_obj else nxt,
                    kind=sym_obj.kind if sym_obj else "endpoint" if nxt.startswith("endpoint:") else "file",
                    file_path=sym_obj.file_path if sym_obj else "",
                    depth=depth + 1,
                    via_edge_type=etype,
                    via_from=current,
                )
            )
            if len(impacted) >= max_nodes:
                break
            queue.append((nxt, depth + 1))

    return ImpactResult(
        root_id=root_id,
        direction=direction,
        max_depth=max_depth,
        engine="sdk",
        impacted=impacted,
        fallback_reason=fallback_reason,
    )


def code_unused(
    graph: CodeGraph,
    *,
    include_tests: bool = False,
    include_private: bool = True,
    exclude_names: Sequence[str] = ("main", "__init__", "__repr__", "__str__"),
) -> list[CodeSymbol]:
    """Return symbols with zero incoming code edges (CALLS/CONSTRUCTS/REFERENCES/TESTS/EXTENDS)."""
    excluded = set(exclude_names)
    incoming_targets: set[str] = set()
    exposed_handlers: set[str] = {ep.handler_id for ep in graph.endpoints}

    for edge in graph.edges:
        if edge.to_id is not None and edge.edge_type in {
            "CALLS",
            "CONSTRUCTS",
            "REFERENCES",
            "EXTENDS",
            "IMPLEMENTS",
            "TESTS",
        }:
            incoming_targets.add(edge.to_id)

    unused: list[CodeSymbol] = []
    for sym in sorted(graph.symbols.values(), key=lambda s: (s.file_path, s.line, s.name)):
        if not include_tests and sym.is_test:
            continue
        if not include_private and sym.name.startswith("_"):
            continue
        if sym.name in excluded:
            continue
        if sym.symbol_id in exposed_handlers:
            continue
        if sym.symbol_id in incoming_targets:
            continue
        unused.append(sym)
    return unused


def code_endpoints(
    graph: CodeGraph,
    *,
    method: str | None = None,
    path_prefix: str | None = None,
) -> list[CodeEndpoint]:
    """List HTTP/RPC endpoints discovered in the code graph."""
    method_filter = method.upper() if method else None
    results: list[CodeEndpoint] = []
    for ep in sorted(graph.endpoints, key=lambda e: (e.path, e.method, e.file_path)):
        if method_filter and method_filter not in ep.method.upper().split(","):
            continue
        if path_prefix and not ep.path.startswith(path_prefix):
            continue
        results.append(ep)
    return results


def at_commit(
    repo_root: str | Path,
    commit: str,
    *,
    exclude_globs: Sequence[str] = DEFAULT_EXCLUDES,
    languages: Sequence[str] | None = None,
    skip_unavailable_parsers: bool = True,
) -> CodeGraph:
    """Build a :class:`CodeGraph` from a specific git commit without checking it out."""
    root = Path(repo_root).resolve(strict=True)
    if not commit or not commit.strip() or commit.strip().startswith("-"):
        raise ValueError("commit must be a non-empty git ref or SHA without a leading '-'.")

    # Resolve ref to full commit SHA safely (prevents flag injection with '--').
    rev_proc = subprocess.run(
        ["git", "-C", str(root), "rev-parse", "--verify", "--end-of-options", f"{commit}^{{commit}}"],
        capture_output=True,
        text=True,
        check=False,
    )
    if rev_proc.returncode != 0:
        raise ValueError(f"Could not resolve git commit '{commit}': {rev_proc.stderr.strip()}")
    sha = rev_proc.stdout.strip()

    tree_proc = subprocess.run(
        ["git", "-C", str(root), "ls-tree", "-r", "--name-only", sha],
        capture_output=True,
        text=True,
        check=True,
    )
    allowed_langs = {lang.lower() for lang in languages} if languages else None
    graph = CodeGraph(root=str(root), commit=sha)

    for rel_posix in sorted(line.strip() for line in tree_proc.stdout.splitlines() if line.strip()):
        if _matches_any(rel_posix, exclude_globs):
            continue
        spec = detect_language(rel_posix)
        if spec is None:
            continue
        if allowed_langs is not None and spec.name not in allowed_langs:
            continue

        show_proc = subprocess.run(
            ["git", "-C", str(root), "show", f"{sha}:{rel_posix}"],
            capture_output=True,
            text=True,
            check=False,
        )
        if show_proc.returncode != 0:
            graph.errors.append({"path": rel_posix, "code": "git_show_failed", "error": show_proc.stderr.strip()})
            continue

        try:
            fidx = parse_file(rel_posix, source=show_proc.stdout, rel_path=rel_posix, language=spec.name)
        except CodeParseError as exc:
            if exc.code == "missing_package" and skip_unavailable_parsers:
                graph.skipped_files.append(rel_posix)
                continue
            graph.errors.append({"path": rel_posix, "code": exc.code, "error": str(exc)})
            continue

        graph.files[rel_posix] = fidx

    graph.rebuild_indexes()
    return graph
