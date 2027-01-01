"""Real JSON-RPC 2.0 MCP stdio server for TigerMem.

- Exposes read-only tools by default; write tools require ``include_write=True``
  (CLI ``--tools write`` or ``--tools all``).
- Guarded ``run_cypher`` rejects mutating Cypher clauses before hitting the store.
- Structured ``ToolError`` responses deduplicate remediation ``hint`` strings
  once per session per error code.
- Zero extra core dependencies; optional ``build_fastmcp_server()`` adapter is
  available when the ``mcp`` package is installed.
"""

from __future__ import annotations

import asyncio
import importlib
import inspect
import json
import re
import sys
from collections.abc import Awaitable, Callable
from typing import IO, Any

from ..runtime import GraphSettings, redact_secrets
from .spec import (
    ERROR_HINTS,
    TOOL_BY_NAME,
    ToolError,
    list_tools,
)

MCP_PROTOCOL_VERSION = "2024-11-05"
SERVER_NAME = "tigermem"
SERVER_VERSION = "0.1.0"

# Matches mutating Cypher keywords outside string literals and comments.
_MUTATING_CYPHER_RE = re.compile(
    r"\b(CREATE|MERGE|DELETE|DETACH|SET|REMOVE|DROP|ALTER|TRUNCATE|LOAD\s+CSV|FOREACH)\b",
    re.IGNORECASE,
)
_CYPHER_STRIP_RE = re.compile(
    r"//[^\n]*|/\*.*?\*/|'(?:\\.|[^'\\])*'|\"(?:\\.|[^\"\\])*\"",
    re.DOTALL,
)


class _ReadOnlyQueryError(ValueError):
    code = "read_only_query"
    field = "query"


def assert_read_only_cypher(query: str) -> None:
    """Reject mutating Cypher clauses.

    Delegates to ``tigermem._cypher_guard.assert_read_only_cypher`` when present
    and enforces an equivalent local guard otherwise.
    """
    if not isinstance(query, str) or not query.strip():
        raise ValueError("query must be a non-empty string")
    try:
        guard_mod = importlib.import_module("tigermem._cypher_guard")
        guard_fn = getattr(guard_mod, "assert_read_only_cypher", None)
        if callable(guard_fn):
            guard_fn(query)
            return
    except ImportError:
        pass

    stripped = _CYPHER_STRIP_RE.sub(" ", query)
    match = _MUTATING_CYPHER_RE.search(stripped)
    if match:
        clause = match.group(1).upper()
        raise _ReadOnlyQueryError(
            f"Read-only query guard rejected mutating clause: {clause}"
        )


class SessionHintTracker:
    """Tracks error codes whose remediation hint has already been sent this session."""

    def __init__(self) -> None:
        self._seen_codes: set[str] = set()

    def hint_for(self, code: str, explicit_hint: str | None = None) -> str | None:
        if code in self._seen_codes:
            return None
        hint = explicit_hint if explicit_hint is not None else ERROR_HINTS.get(code)
        if hint:
            self._seen_codes.add(code)
        return hint

    def reset(self) -> None:
        self._seen_codes.clear()


def _serialize_value(value: Any) -> Any:
    if value is None or isinstance(value, (str, int, float, bool)):
        return value
    if isinstance(value, dict):
        return {str(k): _serialize_value(v) for k, v in value.items()}
    if isinstance(value, (list, tuple)):
        return [_serialize_value(item) for item in value]
    model_dump = getattr(value, "model_dump", None)
    if callable(model_dump):
        return _serialize_value(model_dump(mode="json"))
    to_dict = getattr(value, "to_dict", None)
    if callable(to_dict):
        return _serialize_value(to_dict())
    if hasattr(value, "__dict__"):
        return _serialize_value(vars(value))
    return str(value)


async def _maybe_await(result: Any) -> Any:
    if inspect.isawaitable(result):
        return await result
    return result


def _jsonrpc_result(req_id: Any, result: dict[str, Any]) -> dict[str, Any]:
    return {"jsonrpc": "2.0", "id": req_id, "result": result}


def _jsonrpc_error(req_id: Any, code: int, message: str, data: Any = None) -> dict[str, Any]:
    err: dict[str, Any] = {"code": code, "message": message}
    if data is not None:
        err["data"] = data
    return {"jsonrpc": "2.0", "id": req_id, "error": err}


def _classify_exception(exc: Exception) -> tuple[str, str | None, bool, str | None]:
    code = getattr(exc, "code", None)
    field = getattr(exc, "field", None)
    retryable = bool(getattr(exc, "retryable", False))
    hint = getattr(exc, "hint", None)
    if isinstance(code, str) and code:
        return code, field if isinstance(field, str) else None, retryable, hint if isinstance(hint, str) else None
    if isinstance(exc, KeyError):
        return "not_found", None, False, None
    if isinstance(exc, ValueError):
        return "validation_error", None, False, None
    return "internal_error", None, False, None


ClientProvider = Callable[[], Awaitable[Any] | Any]


class MCPServer:
    """JSON-RPC 2.0 MCP server dispatching TigerMem tools."""

    def __init__(
        self,
        *,
        settings: GraphSettings | None = None,
        client: Any = None,
        client_factory: ClientProvider | None = None,
        include_write: bool | None = None,
    ) -> None:
        self.settings = settings or GraphSettings()
        if include_write is None:
            self.include_write = self.settings.mcp_tools in {"write", "all"}
        else:
            self.include_write = include_write
        self._client = client
        self._client_factory = client_factory
        self._hints = SessionHintTracker()
        self._initialized = False

    async def _get_client(self) -> Any:
        if self._client is not None:
            return self._client
        if self._client_factory is not None:
            self._client = await _maybe_await(self._client_factory())
            return self._client
        from ..runtime import open_client

        self._client = open_client(self.settings)
        return self._client

    def _make_tool_error(
        self,
        *,
        tool: str,
        message: str,
        error_type: str,
        code: str,
        field: str | None = None,
        explicit_hint: str | None = None,
        retryable: bool = False,
    ) -> dict[str, Any]:
        safe_msg = redact_secrets(message, self.settings)
        hint = self._hints.hint_for(code, explicit_hint)
        err = ToolError(
            error=safe_msg,
            error_type=error_type,
            code=code,
            field=field,
            hint=hint,
            retryable=retryable,
            tool=tool,
        )
        payload = err.to_dict()
        return {
            "isError": True,
            "content": [{"type": "text", "text": json.dumps(payload)}],
            "structuredContent": payload,
        }

    def _make_tool_ok(self, data: Any) -> dict[str, Any]:
        serialized = _serialize_value(data)
        return {
            "isError": False,
            "content": [{"type": "text", "text": json.dumps(serialized)}],
            "structuredContent": serialized if isinstance(serialized, dict) else {"value": serialized},
        }

    async def _dispatch_tool(self, name: str, args: dict[str, Any]) -> Any:
        if name == "run_cypher":
            query = args.get("query", "")
            assert_read_only_cypher(query)

        client = await self._get_client()

        handlers: dict[str, Callable[[], Any]] = {
            # Read tools
            "retrieve": lambda: client.retrieve(**args),
            "search": lambda: client.search(**args),
            "neighbors": lambda: client.neighbors(**args),
            "graph_diff": lambda: client.diff(**args),
            "check_answerable": lambda: client.check_answerable(**args),
            "check_citations": lambda: client.check_citations(**args),
            "get_entity": lambda: client.entities.get(**args),
            "list_entities": lambda: client.entities.list(**args),
            "find_entities": lambda: client.entities.find(**args),
            "get_relation": lambda: client.relations.get(**args),
            "list_relations": lambda: client.relations.list(**args),
            "get_preference": lambda: client.preferences.get(**args),
            "list_preferences": lambda: client.preferences.list(**args),
            "get_decision": lambda: client.decisions.get(**args),
            "list_decisions": lambda: client.decisions.list(**args),
            "list_sources": lambda: client.sources.list(**args),
            "run_cypher": lambda: client.run_cypher(**args),
            # Write tools
            "insert_text": lambda: client.insert.text(**args),
            "insert_facts": lambda: client.insert.facts(**args),
            "create_entity": lambda: client.entities.create(**args),
            "delete_entity": lambda: client.entities.delete(**args),
            "merge_entities": lambda: client.entities.merge(**args),
            "unmerge_entities": lambda: client.entities.unmerge(**args),
            "create_relation": lambda: client.relations.create(**args),
            "end_relation": lambda: client.relations.end(**args),
            "delete_relation": lambda: client.relations.delete(**args),
            "maintenance_decay": lambda: client.maintenance.decay(**args),
            "maintenance_prune": lambda: client.maintenance.prune(**args),
            "maintenance_dedupe": lambda: client.maintenance.dedupe(**args),
        }

        if name not in handlers:
            raise KeyError(f"Unknown tool handler: {name}")
        return await _maybe_await(handlers[name]())

    async def handle_message(self, message: dict[str, Any]) -> dict[str, Any] | None:
        """Process a single parsed JSON-RPC 2.0 request or notification."""
        if not isinstance(message, dict) or message.get("jsonrpc") != "2.0":
            return _jsonrpc_error(None, -32600, "Invalid Request: expected JSON-RPC 2.0 object")

        method = message.get("method")
        req_id = message.get("id")
        is_notification = "id" not in message
        params = message.get("params")
        if params is None:
            params = {}
        if not isinstance(method, str) or not isinstance(params, dict):
            return _jsonrpc_error(req_id, -32600, "Invalid Request: bad method or params")

        if method == "notifications/initialized":
            self._initialized = True
            return None

        if method == "initialize":
            self._hints.reset()
            self._initialized = True
            return _jsonrpc_result(
                req_id,
                {
                    "protocolVersion": MCP_PROTOCOL_VERSION,
                    "capabilities": {"tools": {"listChanged": False}},
                    "serverInfo": {"name": SERVER_NAME, "version": SERVER_VERSION},
                },
            )

        if method == "ping":
            return _jsonrpc_result(req_id, {})

        if method == "tools/list":
            specs = [t.to_mcp_dict() for t in list_tools(include_write=self.include_write)]
            return _jsonrpc_result(req_id, {"tools": specs})

        if method == "tools/call":
            tool_name = params.get("name")
            arguments = params.get("arguments") or {}
            if not isinstance(tool_name, str) or not isinstance(arguments, dict):
                return _jsonrpc_error(req_id, -32602, "Invalid params: expected {name: str, arguments: dict}")

            spec = TOOL_BY_NAME.get(tool_name)
            if spec is None:
                return _jsonrpc_result(
                    req_id,
                    self._make_tool_error(
                        tool=tool_name,
                        message=f"Unknown tool: {tool_name}",
                        error_type="NotFoundError",
                        code="tool_not_found",
                        field="name",
                    ),
                )

            if spec.access == "write" and not self.include_write:
                return _jsonrpc_result(
                    req_id,
                    self._make_tool_error(
                        tool=tool_name,
                        message=f"Tool {tool_name!r} requires write mode (--tools write)",
                        error_type="PermissionError",
                        code="write_disabled",
                        field="name",
                    ),
                )

            try:
                result = await self._dispatch_tool(tool_name, arguments)
            except Exception as exc:
                code, field, retryable, explicit_hint = _classify_exception(exc)
                return _jsonrpc_result(
                    req_id,
                    self._make_tool_error(
                        tool=tool_name,
                        message=str(exc) or type(exc).__name__,
                        error_type=type(exc).__name__,
                        code=code,
                        field=field,
                        explicit_hint=explicit_hint,
                        retryable=retryable,
                    ),
                )

            return _jsonrpc_result(req_id, self._make_tool_ok(result))

        if is_notification:
            return None
        return _jsonrpc_error(req_id, -32601, f"Method not found: {method}")

    async def handle_line(self, line: str) -> str | None:
        """Parse one JSON-RPC line and return the encoded JSON-RPC response line."""
        text = line.strip()
        if not text:
            return None
        try:
            payload = json.loads(text)
        except json.JSONDecodeError as exc:
            return json.dumps(_jsonrpc_error(None, -32700, f"Parse error: {exc.msg}"))
        response = await self.handle_message(payload)
        if response is None:
            return None
        return json.dumps(response)

    async def serve_streams(self, inp: IO[str], out: IO[str]) -> None:
        """Serve JSON-RPC 2.0 messages line-by-line over ``inp`` / ``out`` streams."""
        while True:
            line = await asyncio.to_thread(inp.readline)
            if not line:
                break
            reply = await self.handle_line(line)
            if reply is not None:
                out.write(reply + "\n")
                out.flush()


def run_stdio_server(
    *,
    settings: GraphSettings | None = None,
    include_write: bool | None = None,
    client: Any = None,
    client_factory: ClientProvider | None = None,
    inp: IO[str] | None = None,
    out: IO[str] | None = None,
) -> None:
    """Run the MCP stdio server until EOF on stdin."""
    server = MCPServer(
        settings=settings,
        client=client,
        client_factory=client_factory,
        include_write=include_write,
    )
    asyncio.run(server.serve_streams(inp or sys.stdin, out or sys.stdout))


def build_fastmcp_server(
    *,
    settings: GraphSettings | None = None,
    include_write: bool | None = None,
    client: Any = None,
) -> Any:
    """Optional adapter wrapping ``MCPServer`` using the ``mcp`` SDK when installed."""
    mcp_mod = importlib.import_module("mcp.server.fastmcp")
    fastmcp_cls = getattr(mcp_mod, "FastMCP")
    fast_server = fastmcp_cls(SERVER_NAME)
    core = MCPServer(settings=settings, include_write=include_write, client=client)

    for spec in list_tools(include_write=core.include_write):

        async def _runner(_tool_name: str = spec.name, **kwargs: Any) -> dict[str, Any]:
            reply = await core.handle_message(
                {
                    "jsonrpc": "2.0",
                    "id": 1,
                    "method": "tools/call",
                    "params": {"name": _tool_name, "arguments": kwargs},
                }
            )
            assert reply is not None
            return reply["result"]

        _runner.__name__ = spec.name
        _runner.__doc__ = spec.description
        fast_server.add_tool(_runner, name=spec.name, description=spec.description)

    return fast_server


__all__ = [
    "MCP_PROTOCOL_VERSION",
    "SERVER_NAME",
    "SERVER_VERSION",
    "MCPServer",
    "SessionHintTracker",
    "assert_read_only_cypher",
    "build_fastmcp_server",
    "run_stdio_server",
]
