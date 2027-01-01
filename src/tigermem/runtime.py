"""Runtime configuration, environment loading, and store factory for TigerMem.

Settings are resolved in strict precedence order:
1. Explicit keyword/CLI overrides passed to ``GraphSettings.from_env``.
2. ``TIGERMEM_*`` environment variables.
3. Safe local defaults (free, deterministic ``balanced`` tier preset).

Credentials (``tg_token``, ``tg_secret``) are redacted from ``repr()``,
``__str__()``, and ``to_safe_dict()`` so secrets never leak into logs or
error messages.
"""

from __future__ import annotations

import importlib
import os
from collections.abc import Callable, Mapping
from dataclasses import dataclass, field, fields
from typing import Any, Literal

StoreKind = Literal["tigergraph", "sqlite"]
TierLevel = Literal["light", "balanced", "max"]
SchemaMode = Literal["off", "warn", "strict"]
ToolMode = Literal["read", "write", "all"]

REDACTED = "***REDACTED***"
VALID_STORES: tuple[str, ...] = ("tigergraph", "sqlite")
VALID_LEVELS: tuple[str, ...] = ("light", "balanced", "max")
VALID_SCHEMA_MODES: tuple[str, ...] = ("off", "warn", "strict")
VALID_TOOL_MODES: tuple[str, ...] = ("read", "write", "all")

ENV_PREFIX = "TIGERMEM_"
SENSITIVE_FIELDS: frozenset[str] = frozenset({"tg_token", "tg_secret"})

# Mapping from GraphSettings attribute name to its TIGERMEM_* env var name.
ENV_MAP: dict[str, str] = {
    "store": "TIGERMEM_STORE",
    "namespace": "TIGERMEM_NAMESPACE",
    "level": "TIGERMEM_LEVEL",
    "max_tier": "TIGERMEM_MAX_TIER",
    "schema_mode": "TIGERMEM_SCHEMA_MODE",
    "tg_host": "TIGERMEM_TG_HOST",
    "tg_graph": "TIGERMEM_TG_GRAPH",
    "tg_token": "TIGERMEM_TG_TOKEN",
    "tg_secret": "TIGERMEM_TG_SECRET",
    "tg_port": "TIGERMEM_TG_PORT",
    "tg_timeout": "TIGERMEM_TG_TIMEOUT",
    "tg_verify_ssl": "TIGERMEM_TG_VERIFY_SSL",
    "sqlite_path": "TIGERMEM_SQLITE_PATH",
    "mcp_tools": "TIGERMEM_MCP_TOOLS",
    "max_rows": "TIGERMEM_MAX_ROWS",
}

StoreFactory = Callable[["GraphSettings"], Any]
_STORE_REGISTRY: dict[str, StoreFactory] = {}


def _parse_bool(value: Any, *, field_name: str) -> bool:
    if isinstance(value, bool):
        return value
    if isinstance(value, str):
        norm = value.strip().lower()
        if norm in {"1", "true", "yes", "on"}:
            return True
        if norm in {"0", "false", "no", "off"}:
            return False
    raise ValueError(f"Invalid boolean for {field_name}: {value!r}")


def _parse_int(value: Any, *, field_name: str, minimum: int = 1, maximum: int | None = None) -> int:
    if isinstance(value, bool):
        raise ValueError(f"Invalid integer for {field_name}: {value!r}")
    try:
        parsed = int(value)
    except (TypeError, ValueError) as exc:
        raise ValueError(f"Invalid integer for {field_name}: {value!r}") from exc
    if parsed < minimum:
        raise ValueError(f"{field_name} must be >= {minimum}, got {parsed}")
    if maximum is not None and parsed > maximum:
        raise ValueError(f"{field_name} must be <= {maximum}, got {parsed}")
    return parsed


def _parse_float(value: Any, *, field_name: str, minimum: float = 0.0) -> float:
    if isinstance(value, bool):
        raise ValueError(f"Invalid number for {field_name}: {value!r}")
    try:
        parsed = float(value)
    except (TypeError, ValueError) as exc:
        raise ValueError(f"Invalid number for {field_name}: {value!r}") from exc
    if parsed <= minimum:
        raise ValueError(f"{field_name} must be > {minimum}, got {parsed}")
    return parsed


def _clean_optional_str(value: Any) -> str | None:
    if value is None:
        return None
    text = str(value).strip()
    return text or None


def redact_secrets(text: str, settings: GraphSettings | None = None) -> str:
    """Replace any known credential values inside ``text`` with ``***REDACTED***``."""
    out = text
    if settings is not None:
        for secret in (settings.tg_token, settings.tg_secret):
            if secret:
                out = out.replace(secret, REDACTED)
    return out


def register_store(name: str, factory: StoreFactory) -> None:
    """Register a custom store factory by name (e.g. ``'sqlite'``, ``'tigergraph'``)."""
    key = name.strip().lower()
    if not key:
        raise ValueError("Store name must be non-empty")
    _STORE_REGISTRY[key] = factory


def unregister_store(name: str) -> None:
    """Remove a previously registered custom store factory."""
    _STORE_REGISTRY.pop(name.strip().lower(), None)


def registered_stores() -> tuple[str, ...]:
    """Return sorted built-in and custom store names."""
    return tuple(sorted(set(VALID_STORES) | set(_STORE_REGISTRY.keys())))


@dataclass(frozen=True, repr=False)
class GraphSettings:
    """Validated runtime settings shared by SDK, CLI, and MCP surfaces."""

    store: str = "sqlite"
    namespace: str = "default"
    level: str = "balanced"
    max_tier: str | None = None
    schema_mode: str = "warn"
    tg_host: str | None = None
    tg_graph: str | None = None
    tg_token: str | None = field(default=None, repr=False)
    tg_secret: str | None = field(default=None, repr=False)
    tg_port: int = 443
    tg_timeout: float = 30.0
    tg_verify_ssl: bool = True
    sqlite_path: str = ":memory:"
    mcp_tools: str = "read"
    max_rows: int = 500

    def __post_init__(self) -> None:
        store_val = str(self.store).strip().lower()
        if not store_val:
            raise ValueError("store must be non-empty")
        if store_val not in VALID_STORES and store_val not in _STORE_REGISTRY:
            allowed = ", ".join(registered_stores())
            raise ValueError(f"Unsupported store {self.store!r}; expected one of: {allowed}")

        ns = str(self.namespace).strip()
        if not ns:
            raise ValueError("namespace must be non-empty")
        if len(ns.encode("utf-8")) > 1024:
            raise ValueError("namespace exceeds 1024 UTF-8 bytes")

        level_val = str(self.level).strip().lower()
        if level_val not in VALID_LEVELS:
            raise ValueError(f"Unsupported level {self.level!r}; expected one of: {', '.join(VALID_LEVELS)}")

        max_tier_val = _clean_optional_str(self.max_tier)
        if max_tier_val is not None:
            max_tier_val = max_tier_val.lower()
            if max_tier_val not in VALID_LEVELS:
                raise ValueError(
                    f"Unsupported max_tier {self.max_tier!r}; expected one of: {', '.join(VALID_LEVELS)}"
                )

        schema_val = str(self.schema_mode).strip().lower()
        if schema_val not in VALID_SCHEMA_MODES:
            raise ValueError(
                f"Unsupported schema_mode {self.schema_mode!r}; expected one of: {', '.join(VALID_SCHEMA_MODES)}"
            )

        mcp_tools_val = str(self.mcp_tools).strip().lower()
        if mcp_tools_val not in VALID_TOOL_MODES:
            raise ValueError(
                f"Unsupported mcp_tools {self.mcp_tools!r}; expected one of: {', '.join(VALID_TOOL_MODES)}"
            )

        port_val = _parse_int(self.tg_port, field_name="tg_port", minimum=1, maximum=65535)
        timeout_val = _parse_float(self.tg_timeout, field_name="tg_timeout", minimum=0.0)
        verify_val = _parse_bool(self.tg_verify_ssl, field_name="tg_verify_ssl")
        max_rows_val = _parse_int(self.max_rows, field_name="max_rows", minimum=1, maximum=100_000)

        sqlite_val = str(self.sqlite_path).strip() or ":memory:"

        object.__setattr__(self, "store", store_val)
        object.__setattr__(self, "namespace", ns)
        object.__setattr__(self, "level", level_val)
        object.__setattr__(self, "max_tier", max_tier_val)
        object.__setattr__(self, "schema_mode", schema_val)
        object.__setattr__(self, "tg_host", _clean_optional_str(self.tg_host))
        object.__setattr__(self, "tg_graph", _clean_optional_str(self.tg_graph))
        object.__setattr__(self, "tg_token", _clean_optional_str(self.tg_token))
        object.__setattr__(self, "tg_secret", _clean_optional_str(self.tg_secret))
        object.__setattr__(self, "tg_port", port_val)
        object.__setattr__(self, "tg_timeout", timeout_val)
        object.__setattr__(self, "tg_verify_ssl", verify_val)
        object.__setattr__(self, "sqlite_path", sqlite_val)
        object.__setattr__(self, "mcp_tools", mcp_tools_val)
        object.__setattr__(self, "max_rows", max_rows_val)

    @classmethod
    def from_env(
        cls,
        env: Mapping[str, str] | None = None,
        **overrides: Any,
    ) -> GraphSettings:
        """Build ``GraphSettings`` from ``TIGERMEM_*`` env vars and explicit overrides.

        ``None`` values in ``overrides`` are ignored so argparse defaults can be
        forwarded directly without clobbering environment variables.
        """
        source = os.environ if env is None else env
        resolved: dict[str, Any] = {}

        for attr, env_name in ENV_MAP.items():
            if env_name in source and source[env_name] != "":
                resolved[attr] = source[env_name]

        # If a user configured TigerGraph Savanna host/graph without explicitly
        # setting TIGERMEM_STORE, auto-select tigergraph.
        if "store" not in resolved and ("tg_host" in resolved or "tg_graph" in resolved):
            resolved["store"] = "tigergraph"

        valid_attrs = {f.name for f in fields(cls)}
        for key, value in overrides.items():
            if key not in valid_attrs:
                raise ValueError(f"Unknown setting override: {key!r}")
            if value is not None:
                resolved[key] = value

        return cls(**resolved)

    def validate_for_store(self) -> None:
        """Raise ``ValueError`` if required connection fields for the chosen store are missing."""
        if self.store == "tigergraph":
            missing: list[str] = []
            if not self.tg_host:
                missing.append("TIGERMEM_TG_HOST (--tg-host)")
            if not self.tg_graph:
                missing.append("TIGERMEM_TG_GRAPH (--tg-graph)")
            if not (self.tg_token or self.tg_secret):
                missing.append("TIGERMEM_TG_TOKEN or TIGERMEM_TG_SECRET")
            if missing:
                raise ValueError(
                    "TigerGraph store configuration incomplete; missing: " + ", ".join(missing)
                )

    def to_safe_dict(self) -> dict[str, Any]:
        """Serialize settings with credentials redacted."""
        out: dict[str, Any] = {}
        for f in fields(self):
            val = getattr(self, f.name)
            if f.name in SENSITIVE_FIELDS:
                out[f.name] = REDACTED if val else None
            else:
                out[f.name] = val
        return out

    def __repr__(self) -> str:
        safe = self.to_safe_dict()
        parts = ", ".join(f"{k}={v!r}" for k, v in safe.items())
        return f"GraphSettings({parts})"

    def __str__(self) -> str:
        return self.__repr__()


def _import_store_class(module_path: str, class_name: str) -> type[Any]:
    module = importlib.import_module(module_path)
    cls = getattr(module, class_name, None)
    if cls is None:
        raise RuntimeError(f"Expected {class_name} in {module_path}")
    return cls


def create_store(settings: GraphSettings) -> Any:
    """Instantiate the configured ``GraphStore`` from ``settings``."""
    settings.validate_for_store()

    if settings.store in _STORE_REGISTRY:
        return _STORE_REGISTRY[settings.store](settings)

    if settings.store == "sqlite":
        sqlite_cls = _import_store_class("tigermem.stores.sqlite", "SQLiteStore")
        return sqlite_cls(path=settings.sqlite_path)

    if settings.store == "tigergraph":
        tg_cls = _import_store_class("tigermem.stores.tigergraph", "TigerGraphStore")
        return tg_cls(
            host=settings.tg_host,
            graph=settings.tg_graph,
            token=settings.tg_token,
            secret=settings.tg_secret,
            port=settings.tg_port,
            timeout=settings.tg_timeout,
            verify_ssl=settings.tg_verify_ssl,
        )

    allowed = ", ".join(registered_stores())
    raise ValueError(f"Unsupported store {settings.store!r}; expected one of: {allowed}")


def open_client(settings: GraphSettings, **client_kwargs: Any) -> Any:
    """Create a store and wrap it in ``tigermem.client.TigerMem``."""
    store = create_store(settings)
    client_cls = _import_store_class("tigermem.client", "TigerMem")
    return client_cls(
        store=store,
        namespace=settings.namespace,
        level=settings.level,
        max_tier=settings.max_tier,
        schema_mode=settings.schema_mode,
        **client_kwargs,
    )


__all__ = [
    "ENV_MAP",
    "ENV_PREFIX",
    "REDACTED",
    "SENSITIVE_FIELDS",
    "VALID_LEVELS",
    "VALID_SCHEMA_MODES",
    "VALID_STORES",
    "VALID_TOOL_MODES",
    "GraphSettings",
    "SchemaMode",
    "StoreFactory",
    "StoreKind",
    "TierLevel",
    "ToolMode",
    "create_store",
    "open_client",
    "redact_secrets",
    "register_store",
    "registered_stores",
    "unregister_store",
]
