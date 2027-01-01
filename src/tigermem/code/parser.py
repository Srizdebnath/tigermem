"""Code parser for TigerMem code graphs.

Includes:
- Real Python stdlib ``ast`` parser (no optional dependencies required).
- Optional ``tree-sitter`` adapter covering all 18 languages declared in
  ``languages.json``.
"""

from __future__ import annotations

import ast
import fnmatch
import importlib
import json
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field
from pathlib import Path, PurePosixPath
from typing import Any

_LANGUAGES_PATH = Path(__file__).with_name("languages.json")

_HTTP_ROUTE_DECORATORS = frozenset(
    {"get", "post", "put", "patch", "delete", "head", "options", "route", "api_view", "websocket"}
)


class CodeParseError(RuntimeError):
    """Structured error raised when parsing fails or an optional parser extra is missing."""

    def __init__(
        self,
        message: str,
        *,
        code: str = "code_parse_failed",
        language: str | None = None,
        hint: str | None = None,
    ) -> None:
        super().__init__(message)
        self.code = code
        self.language = language
        self.hint = hint or (
            "Install the optional 'code' extra (pip install 'tigermem[code]') "
            "for tree-sitter parsing across non-Python languages."
        )
        self.retryable = False


@dataclass(frozen=True)
class LanguageSpec:
    name: str
    extensions: tuple[str, ...]
    tree_sitter_module: str
    tree_sitter_attr: str = "language"
    test_patterns: tuple[str, ...] = ()
    node_types: dict[str, tuple[str, ...]] = field(default_factory=dict)
    builtin_parser: str | None = None


@dataclass(frozen=True)
class CodeSymbol:
    """Extracted code symbol (function, method, class, interface, type, etc.)."""

    symbol_id: str
    name: str
    kind: str  # "function" | "method" | "class" | "async_function" | "interface" | "type"
    file_path: str
    line: int
    end_line: int
    parent: str | None = None
    is_test: bool = False
    is_exported: bool = True
    signature: str | None = None
    decorators: tuple[str, ...] = ()
    language: str = "python"


@dataclass(frozen=True)
class CodeEdge:
    """Extracted directed code relationship."""

    from_id: str
    edge_type: str  # "CALLS" | "IMPORTS" | "CONSTRUCTS" | "REFERENCES" | "EXTENDS" | "EXPOSES" | "TESTS"
    to_name: str
    file_path: str
    line: int
    to_id: str | None = None


@dataclass(frozen=True)
class CodeEndpoint:
    """Extracted HTTP/RPC route endpoint."""

    endpoint_id: str
    method: str
    path: str
    handler_id: str
    handler_name: str
    file_path: str
    line: int


@dataclass
class CodeFileIndex:
    """Structured parse output for a single source file."""

    file_path: str
    language: str
    parser: str
    symbols: list[CodeSymbol] = field(default_factory=list)
    edges: list[CodeEdge] = field(default_factory=list)
    imports: list[str] = field(default_factory=list)
    endpoints: list[CodeEndpoint] = field(default_factory=list)
    is_test_file: bool = False


def load_languages() -> dict[str, LanguageSpec]:
    """Load the 18 language specifications from ``languages.json``."""
    raw = json.loads(_LANGUAGES_PATH.read_text(encoding="utf-8"))
    specs: dict[str, LanguageSpec] = {}
    for entry in raw.get("languages", []):
        node_types_raw: Mapping[str, Sequence[str]] = entry.get("node_types", {})
        node_types = {k: tuple(v) for k, v in node_types_raw.items()}
        spec = LanguageSpec(
            name=str(entry["name"]),
            extensions=tuple(str(ext).lower() for ext in entry.get("extensions", [])),
            tree_sitter_module=str(entry["tree_sitter_module"]),
            tree_sitter_attr=str(entry.get("tree_sitter_attr", "language")),
            test_patterns=tuple(str(p) for p in entry.get("test_patterns", [])),
            node_types=node_types,
            builtin_parser=entry.get("builtin_parser"),
        )
        specs[spec.name] = spec
    return specs


_LANG_CACHE: dict[str, LanguageSpec] | None = None


def supported_languages() -> dict[str, LanguageSpec]:
    global _LANG_CACHE
    if _LANG_CACHE is None:
        _LANG_CACHE = load_languages()
    return dict(_LANG_CACHE)


def detect_language(path: str | Path) -> LanguageSpec | None:
    """Detect language specification from a file path extension."""
    suffix = Path(path).suffix.lower()
    if not suffix:
        return None
    for spec in supported_languages().values():
        if suffix in spec.extensions:
            return spec
    return None


def _is_test_path(rel_posix: str, spec: LanguageSpec) -> bool:
    pure = PurePosixPath(rel_posix)
    for pat in spec.test_patterns:
        if fnmatch.fnmatch(rel_posix, pat) or pure.match(pat):
            return True
        if pat.endswith("/**"):
            prefix = pat[:-3]
            if rel_posix.startswith(prefix + "/"):
                return True
        if fnmatch.fnmatch(pure.name, pat):
            return True
    return False


def _symbol_id(file_path: str, qualified_name: str) -> str:
    return f"sym:{file_path}::{qualified_name}"


def _decorator_label(node: ast.expr) -> str:
    if isinstance(node, ast.Name):
        return node.id
    if isinstance(node, ast.Attribute):
        base = _decorator_label(node.value)
        return f"{base}.{node.attr}" if base else node.attr
    if isinstance(node, ast.Call):
        return _decorator_label(node.func)
    return ""


def _extract_route_from_decorator(dec: ast.expr) -> tuple[str, str] | None:
    if not isinstance(dec, ast.Call):
        return None
    func = dec.func
    if not isinstance(func, ast.Attribute):
        return None
    attr = func.attr.lower()
    if attr not in _HTTP_ROUTE_DECORATORS:
        return None
    path_val = ""
    if dec.args and isinstance(dec.args[0], ast.Constant) and isinstance(dec.args[0].value, str):
        path_val = dec.args[0].value
    if not path_val:
        return None
    method = attr.upper()
    if attr == "route":
        method = "GET"
        for kw in dec.keywords:
            if kw.arg == "methods" and isinstance(kw.value, (ast.List, ast.Tuple)):
                methods = [
                    str(elt.value).upper()
                    for elt in kw.value.elts
                    if isinstance(elt, ast.Constant) and isinstance(elt.value, str)
                ]
                if methods:
                    method = ",".join(methods)
    return method, path_val


def _dotted_name(node: ast.expr) -> str | None:
    if isinstance(node, ast.Name):
        return node.id
    if isinstance(node, ast.Attribute):
        prefix = _dotted_name(node.value)
        return f"{prefix}.{node.attr}" if prefix else node.attr
    return None


class _PythonAstVisitor(ast.NodeVisitor):
    def __init__(self, file_path: str, is_test_file: bool) -> None:
        self.file_path = file_path
        self.is_test_file = is_test_file
        self.file_node_id = f"file:{file_path}"
        self.scope_stack: list[tuple[str, str, str]] = []  # (qualified_name, symbol_id, kind)
        self.symbols: list[CodeSymbol] = []
        self.edges: list[CodeEdge] = []
        self.imports: list[str] = []
        self.endpoints: list[CodeEndpoint] = []
        self.class_names: set[str] = set()
        self._pending_calls: list[tuple[str, str, int]] = []

    def _current_owner_id(self) -> str:
        if self.scope_stack:
            return self.scope_stack[-1][1]
        return self.file_node_id

    def visit_Import(self, node: ast.Import) -> None:
        owner = self._current_owner_id()
        for alias in node.names:
            self.imports.append(alias.name)
            self.edges.append(
                CodeEdge(
                    from_id=owner, edge_type="IMPORTS", to_name=alias.name, file_path=self.file_path, line=node.lineno
                )
            )

    def visit_ImportFrom(self, node: ast.ImportFrom) -> None:
        owner = self._current_owner_id()
        module = ("." * (node.level or 0)) + (node.module or "")
        for alias in node.names:
            target = f"{module}.{alias.name}" if module and not module.endswith(".") else f"{module}{alias.name}"
            self.imports.append(target)
            self.edges.append(
                CodeEdge(from_id=owner, edge_type="IMPORTS", to_name=target, file_path=self.file_path, line=node.lineno)
            )

    def visit_ClassDef(self, node: ast.ClassDef) -> None:
        prefix = f"{self.scope_stack[-1][0]}." if self.scope_stack else ""
        qname = f"{prefix}{node.name}"
        sym_id = _symbol_id(self.file_path, qname)
        parent_id = self.scope_stack[-1][1] if self.scope_stack else None
        is_test = self.is_test_file or node.name.startswith("Test")
        decorators = tuple(d for d in (_decorator_label(dec) for dec in node.decorator_list) if d)
        self.class_names.add(node.name)

        self.symbols.append(
            CodeSymbol(
                symbol_id=sym_id,
                name=node.name,
                kind="class",
                file_path=self.file_path,
                line=node.lineno,
                end_line=getattr(node, "end_lineno", node.lineno) or node.lineno,
                parent=parent_id,
                is_test=is_test,
                is_exported=not node.name.startswith("_"),
                decorators=decorators,
                language="python",
            )
        )
        for base in node.bases:
            base_name = _dotted_name(base)
            if base_name:
                self.edges.append(
                    CodeEdge(
                        from_id=sym_id,
                        edge_type="EXTENDS",
                        to_name=base_name,
                        file_path=self.file_path,
                        line=node.lineno,
                    )
                )

        self.scope_stack.append((qname, sym_id, "class"))
        self.generic_visit(node)
        self.scope_stack.pop()

    def _visit_func(self, node: ast.FunctionDef | ast.AsyncFunctionDef) -> None:
        in_class = bool(self.scope_stack and self.scope_stack[-1][2] == "class")
        prefix = f"{self.scope_stack[-1][0]}." if self.scope_stack else ""
        qname = f"{prefix}{node.name}"
        sym_id = _symbol_id(self.file_path, qname)
        parent_id = self.scope_stack[-1][1] if self.scope_stack else None
        kind = "method" if in_class else ("async_function" if isinstance(node, ast.AsyncFunctionDef) else "function")
        is_test = node.name.startswith("test_") or (self.is_test_file and node.name.startswith("test"))
        decorators = tuple(d for d in (_decorator_label(dec) for dec in node.decorator_list) if d)

        args = [a.arg for a in node.args.posonlyargs] + [a.arg for a in node.args.args]
        sig = f"{'async ' if isinstance(node, ast.AsyncFunctionDef) else ''}def {node.name}({', '.join(args)})"

        self.symbols.append(
            CodeSymbol(
                symbol_id=sym_id,
                name=node.name,
                kind=kind,
                file_path=self.file_path,
                line=node.lineno,
                end_line=getattr(node, "end_lineno", node.lineno) or node.lineno,
                parent=parent_id,
                is_test=is_test,
                is_exported=not node.name.startswith("_") or (node.name.startswith("__") and node.name.endswith("__")),
                signature=sig,
                decorators=decorators,
                language="python",
            )
        )

        for dec in node.decorator_list:
            route = _extract_route_from_decorator(dec)
            if route is not None:
                method, route_path = route
                ep_id = f"endpoint:{method} {route_path}"
                self.endpoints.append(
                    CodeEndpoint(
                        endpoint_id=ep_id,
                        method=method,
                        path=route_path,
                        handler_id=sym_id,
                        handler_name=qname,
                        file_path=self.file_path,
                        line=dec.lineno,
                    )
                )
                self.edges.append(
                    CodeEdge(
                        from_id=sym_id,
                        edge_type="EXPOSES",
                        to_name=ep_id,
                        to_id=ep_id,
                        file_path=self.file_path,
                        line=dec.lineno,
                    )
                )

        self.scope_stack.append((qname, sym_id, kind))
        self.generic_visit(node)
        self.scope_stack.pop()

    def visit_FunctionDef(self, node: ast.FunctionDef) -> None:
        self._visit_func(node)

    def visit_AsyncFunctionDef(self, node: ast.AsyncFunctionDef) -> None:
        self._visit_func(node)

    def visit_Call(self, node: ast.Call) -> None:
        owner = self._current_owner_id()
        target = _dotted_name(node.func)
        if target:
            self._pending_calls.append((owner, target, node.lineno))
        self.generic_visit(node)

    def finalize(self) -> None:
        test_ids = {s.symbol_id for s in self.symbols if s.is_test}
        for owner, target, lineno in self._pending_calls:
            leaf = target.split(".")[-1]
            edge_type = "CONSTRUCTS" if leaf in self.class_names else "CALLS"
            self.edges.append(
                CodeEdge(from_id=owner, edge_type=edge_type, to_name=target, file_path=self.file_path, line=lineno)
            )
            if owner in test_ids and edge_type in {"CALLS", "CONSTRUCTS"}:
                self.edges.append(
                    CodeEdge(from_id=owner, edge_type="TESTS", to_name=target, file_path=self.file_path, line=lineno)
                )


def parse_python_ast(source: str, file_path: str, *, is_test_file: bool = False) -> CodeFileIndex:
    """Parse Python source code using the standard library ``ast`` module."""
    try:
        tree = ast.parse(source, filename=file_path)
    except SyntaxError as exc:
        raise CodeParseError(
            f"Python syntax error in '{file_path}' at line {exc.lineno}: {exc.msg}",
            code="syntax_error",
            language="python",
            hint="Fix the Python syntax error before indexing this file.",
        ) from exc

    visitor = _PythonAstVisitor(file_path=file_path, is_test_file=is_test_file)
    visitor.visit(tree)
    visitor.finalize()
    return CodeFileIndex(
        file_path=file_path,
        language="python",
        parser="stdlib_ast",
        symbols=visitor.symbols,
        edges=visitor.edges,
        imports=sorted(dict.fromkeys(visitor.imports)),
        endpoints=visitor.endpoints,
        is_test_file=is_test_file,
    )


def _load_tree_sitter_language(spec: LanguageSpec) -> Any:
    """Attempt to import ``tree_sitter`` and the language grammar capsule."""
    try:
        ts = importlib.import_module("tree_sitter")
    except ImportError as exc:
        raise CodeParseError(
            f"Optional package 'tree-sitter' is required to parse '{spec.name}' files.",
            code="missing_package",
            language=spec.name,
            hint="Install optional dependencies with: pip install 'tigermem[code]'",
        ) from exc

    try:
        lang_mod = importlib.import_module(spec.tree_sitter_module)
        lang_fn = getattr(lang_mod, spec.tree_sitter_attr)
        language = ts.Language(lang_fn())
        return ts.Parser(language)
    except (ImportError, AttributeError) as exc:
        raise CodeParseError(
            f"Optional tree-sitter grammar '{spec.tree_sitter_module}' is not installed for '{spec.name}'.",
            code="missing_package",
            language=spec.name,
            hint=f"Install '{spec.tree_sitter_module}' or pip install 'tigermem[code]'.",
        ) from exc


def parse_with_tree_sitter(
    source: str, file_path: str, spec: LanguageSpec, *, is_test_file: bool = False
) -> CodeFileIndex:
    """Parse source code with optional ``tree-sitter`` using rules from ``languages.json``."""
    parser = _load_tree_sitter_language(spec)
    source_bytes = source.encode("utf-8")
    tree = parser.parse(source_bytes)
    root = tree.root_node

    func_types = set(spec.node_types.get("function", ()))
    class_types = set(spec.node_types.get("class", ()))
    import_types = set(spec.node_types.get("import", ()))
    call_types = set(spec.node_types.get("call", ()))
    construct_types = set(spec.node_types.get("construct", ()))
    ident_types = set(spec.node_types.get("identifier", ()))

    symbols: list[CodeSymbol] = []
    edges: list[CodeEdge] = []
    imports: list[str] = []

    def node_text(node: Any) -> str:
        return source_bytes[node.start_byte : node.end_byte].decode("utf-8", errors="replace")

    def find_name(node: Any) -> str | None:
        name_node = node.child_by_field_name("name") if hasattr(node, "child_by_field_name") else None
        if name_node is not None:
            return node_text(name_node)
        for child in node.children:
            if child.type in ident_types:
                return node_text(child)
        return None

    def walk(node: Any, owner_id: str, owner_qname: str | None) -> None:
        ntype = node.type
        line = int(node.start_point[0]) + 1
        end_line = int(node.end_point[0]) + 1

        if ntype in class_types:
            name = find_name(node)
            if name:
                qname = f"{owner_qname}.{name}" if owner_qname else name
                sym_id = _symbol_id(file_path, qname)
                symbols.append(
                    CodeSymbol(
                        symbol_id=sym_id,
                        name=name,
                        kind="class",
                        file_path=file_path,
                        line=line,
                        end_line=end_line,
                        parent=owner_id if owner_qname else None,
                        is_test=is_test_file,
                        language=spec.name,
                    )
                )
                for child in node.children:
                    walk(child, sym_id, qname)
                return

        if ntype in func_types:
            name = find_name(node)
            if name:
                qname = f"{owner_qname}.{name}" if owner_qname else name
                sym_id = _symbol_id(file_path, qname)
                kind = "method" if owner_qname else "function"
                symbols.append(
                    CodeSymbol(
                        symbol_id=sym_id,
                        name=name,
                        kind=kind,
                        file_path=file_path,
                        line=line,
                        end_line=end_line,
                        parent=owner_id if owner_qname else None,
                        is_test=is_test_file or name.lower().startswith("test"),
                        language=spec.name,
                    )
                )
                for child in node.children:
                    walk(child, sym_id, qname)
                return

        if ntype in import_types:
            text = node_text(node).strip()
            imports.append(text)
            edges.append(CodeEdge(from_id=owner_id, edge_type="IMPORTS", to_name=text, file_path=file_path, line=line))

        if ntype in construct_types:
            callee = find_name(node)
            if callee:
                edges.append(
                    CodeEdge(from_id=owner_id, edge_type="CONSTRUCTS", to_name=callee, file_path=file_path, line=line)
                )
        elif ntype in call_types:
            fn_node = node.child_by_field_name("function") if hasattr(node, "child_by_field_name") else None
            callee = node_text(fn_node) if fn_node is not None else find_name(node)
            if callee:
                edges.append(
                    CodeEdge(from_id=owner_id, edge_type="CALLS", to_name=callee, file_path=file_path, line=line)
                )

        for child in node.children:
            walk(child, owner_id, owner_qname)

    walk(root, f"file:{file_path}", None)
    return CodeFileIndex(
        file_path=file_path,
        language=spec.name,
        parser="tree_sitter",
        symbols=symbols,
        edges=edges,
        imports=sorted(dict.fromkeys(imports)),
        endpoints=[],
        is_test_file=is_test_file,
    )


def available_parsers() -> dict[str, str]:
    """Report which parser backend is available for each of the 18 supported languages."""
    status: dict[str, str] = {}
    has_ts = False
    try:
        importlib.import_module("tree_sitter")
        has_ts = True
    except ImportError:
        has_ts = False

    for name, spec in supported_languages().items():
        if spec.builtin_parser == "stdlib_ast":
            status[name] = "stdlib_ast"
        elif has_ts:
            try:
                importlib.import_module(spec.tree_sitter_module)
                status[name] = "tree_sitter"
            except ImportError:
                status[name] = "unavailable"
        else:
            status[name] = "unavailable"
    return status


def parse_file(
    path: str | Path,
    source: str | None = None,
    *,
    rel_path: str | None = None,
    language: str | None = None,
    require_tree_sitter: bool = False,
) -> CodeFileIndex:
    """Parse a source file into symbols, edges, imports, and endpoints.

    Uses Python's stdlib ``ast`` module for Python files by default, and
    optional ``tree-sitter`` for all 18 supported languages.
    """
    fpath = Path(path)
    display_path = (rel_path or fpath.as_posix()).replace("\\", "/")
    if language is not None:
        spec = supported_languages().get(language.lower())
        if spec is None:
            raise CodeParseError(
                f"Unsupported language '{language}'.",
                code="unsupported_language",
                language=language,
                hint=f"Supported languages: {', '.join(sorted(supported_languages()))}.",
            )
    else:
        spec = detect_language(fpath)
        if spec is None:
            raise CodeParseError(
                f"Could not detect language for '{display_path}'.",
                code="unsupported_language",
                hint="Pass an explicit supported language or use a recognized file extension.",
            )

    content = source if source is not None else fpath.read_text(encoding="utf-8", errors="replace")
    is_test = _is_test_path(display_path, spec)

    if spec.name == "python" and not require_tree_sitter:
        return parse_python_ast(content, display_path, is_test_file=is_test)
    return parse_with_tree_sitter(content, display_path, spec, is_test_file=is_test)
