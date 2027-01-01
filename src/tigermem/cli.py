"""Command-line interface for TigerMem (``tigermem``)."""

from __future__ import annotations

import argparse
import asyncio
import inspect
import json
import sys
from collections.abc import Sequence
from pathlib import Path
from typing import Any

from ._export_tg_schema import export_typed_schema, export_typed_schema_to_files
from .mcp.server import run_stdio_server
from .runtime import (
    VALID_LEVELS,
    VALID_SCHEMA_MODES,
    VALID_TOOL_MODES,
    GraphSettings,
    create_store,
    open_client,
    redact_secrets,
    registered_stores,
)

SUPPORTED_AGENTS: tuple[str, ...] = ("claude", "cursor", "codex", "vscode", "gemini", "windsurf")

_AGENT_CONFIG_PATHS: dict[str, Path] = {
    "claude": Path.home() / ".claude.json",
    "cursor": Path.home() / ".cursor" / "mcp.json",
    "codex": Path.home() / ".codex" / "config.json",
    "vscode": Path(".vscode") / "mcp.json",
    "gemini": Path.home() / ".gemini" / "settings.json",
    "windsurf": Path.home() / ".codeium" / "windsurf" / "mcp_config.json",
}


async def _maybe_await(value: Any) -> Any:
    if inspect.isawaitable(value):
        return await value
    return value


def _serialize(value: Any) -> Any:
    if value is None or isinstance(value, (str, int, float, bool)):
        return value
    if isinstance(value, dict):
        return {str(k): _serialize(v) for k, v in value.items()}
    if isinstance(value, (list, tuple)):
        return [_serialize(v) for v in value]
    model_dump = getattr(value, "model_dump", None)
    if callable(model_dump):
        return _serialize(model_dump(mode="json"))
    to_dict = getattr(value, "to_dict", None)
    if callable(to_dict):
        return _serialize(to_dict())
    if hasattr(value, "__dict__"):
        return _serialize(vars(value))
    return str(value)


def _emit(data: Any, *, as_json: bool = True) -> None:
    if as_json:
        print(json.dumps(_serialize(data), indent=2))
    else:
        print(data)


def _settings_from_args(args: argparse.Namespace) -> GraphSettings:
    return GraphSettings.from_env(
        store=getattr(args, "store", None),
        namespace=getattr(args, "namespace", None),
        level=getattr(args, "level", None),
        max_tier=getattr(args, "max_tier", None),
        schema_mode=getattr(args, "schema_mode", None),
        tg_host=getattr(args, "tg_host", None),
        tg_graph=getattr(args, "tg_graph", None),
        tg_token=getattr(args, "tg_token", None),
        tg_secret=getattr(args, "tg_secret", None),
        tg_port=getattr(args, "tg_port", None),
        sqlite_path=getattr(args, "sqlite_path", None),
        mcp_tools=getattr(args, "tools", None),
    )


def _agent_mcp_entry(agent: str, settings: GraphSettings, *, include_write: bool) -> dict[str, Any]:
    cmd_args = ["mcp"]
    if include_write:
        cmd_args.extend(["--tools", "write"])
    env: dict[str, str] = {
        "TIGERMEM_STORE": settings.store,
        "TIGERMEM_NAMESPACE": settings.namespace,
    }
    if settings.store == "tigergraph":
        if settings.tg_host:
            env["TIGERMEM_TG_HOST"] = settings.tg_host
        if settings.tg_graph:
            env["TIGERMEM_TG_GRAPH"] = settings.tg_graph
    else:
        env["TIGERMEM_SQLITE_PATH"] = settings.sqlite_path

    entry = {"command": "tigermem", "args": cmd_args, "env": env}
    if agent == "vscode":
        return {"servers": {"tigermem": {"type": "stdio", **entry}}}
    return {"mcpServers": {"tigermem": entry}}


def _cmd_init(args: argparse.Namespace, settings: GraphSettings) -> int:
    env_file = Path(args.path)
    content = (
        "# TigerMem environment configuration\n"
        f"TIGERMEM_STORE={settings.store}\n"
        f"TIGERMEM_NAMESPACE={settings.namespace}\n"
        f"TIGERMEM_LEVEL={settings.level}\n"
        "TIGERMEM_TG_HOST=\n"
        "TIGERMEM_TG_GRAPH=\n"
        "TIGERMEM_TG_TOKEN=\n"
        "TIGERMEM_TG_SECRET=\n"
        "TIGERMEM_TG_PORT=443\n"
        f"TIGERMEM_SQLITE_PATH={settings.sqlite_path}\n"
    )
    if args.dry_run:
        _emit({"path": str(env_file), "dry_run": True, "content": content})
        return 0
    if env_file.exists() and not args.force:
        print(f"Refusing to overwrite existing {env_file} (pass --force to overwrite)", file=sys.stderr)
        return 1
    env_file.parent.mkdir(parents=True, exist_ok=True)
    env_file.write_text(content, encoding="utf-8")
    _emit({"path": str(env_file), "created": True})
    return 0


def _cmd_install(args: argparse.Namespace, settings: GraphSettings) -> int:
    agent = args.agent.lower()
    if agent not in SUPPORTED_AGENTS:
        print(f"Unsupported agent {agent!r}; expected one of: {', '.join(SUPPORTED_AGENTS)}", file=sys.stderr)
        return 1
    config_snippet = _agent_mcp_entry(agent, settings, include_write=args.tools in {"write", "all"})
    target = Path(args.config_path) if args.config_path else _AGENT_CONFIG_PATHS[agent]
    if args.dry_run:
        _emit({"agent": agent, "config_path": str(target), "dry_run": True, "config": config_snippet})
        return 0

    existing: dict[str, Any] = {}
    if target.exists():
        raw = target.read_text(encoding="utf-8").strip()
        if raw:
            existing = json.loads(raw)
    root_key = "servers" if agent == "vscode" else "mcpServers"
    merged_servers = dict(existing.get(root_key, {}))
    merged_servers.update(config_snippet[root_key])
    existing[root_key] = merged_servers

    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(json.dumps(existing, indent=2) + "\n", encoding="utf-8")
    _emit({"agent": agent, "config_path": str(target), "installed": True})
    return 0


def _cmd_doctor(settings: GraphSettings) -> int:
    report: dict[str, Any] = {
        "ok": True,
        "settings": settings.to_safe_dict(),
        "checks": {},
    }
    try:
        settings.validate_for_store()
        report["checks"]["config"] = {"ok": True}
    except ValueError as exc:
        report["ok"] = False
        report["checks"]["config"] = {"ok": False, "error": redact_secrets(str(exc), settings)}
        _emit(report)
        return 1

    try:
        store = create_store(settings)
        report["checks"]["store_factory"] = {"ok": True, "type": type(store).__name__}
        init_fn = getattr(store, "initialize", None)
        if callable(init_fn):
            asyncio.run(_maybe_await(init_fn()))
            report["checks"]["initialize"] = {"ok": True}
        close_fn = getattr(store, "close", None)
        if callable(close_fn):
            asyncio.run(_maybe_await(close_fn()))
    except Exception as exc:
        report["ok"] = False
        report["checks"]["store"] = {"ok": False, "error": redact_secrets(str(exc), settings)}
        _emit(report)
        return 1

    _emit(report)
    return 0


async def _with_client(settings: GraphSettings, fn: Any) -> Any:
    client = open_client(settings)
    try:
        store = getattr(client, "store", None)
        if store is not None and callable(getattr(store, "initialize", None)):
            await _maybe_await(store.initialize())
        return await _maybe_await(fn(client))
    finally:
        close_fn = getattr(client, "close", None)
        if callable(close_fn):
            await _maybe_await(close_fn())


def _parse_json_arg(raw: str | None, *, default: Any = None) -> Any:
    if raw is None:
        return default
    return json.loads(raw)


def _add_global_flags(parser: argparse.ArgumentParser) -> None:
    parser.add_argument("--store", choices=registered_stores(), default=None, help="Graph store backend.")
    parser.add_argument("--namespace", "-n", default=None, help="Isolated graph namespace.")
    parser.add_argument("--level", choices=VALID_LEVELS, default=None, help="Capability preset.")
    parser.add_argument("--max-tier", choices=VALID_LEVELS, default=None, help="Cost/tier ceiling.")
    parser.add_argument("--schema-mode", choices=VALID_SCHEMA_MODES, default=None, help="TBox validation mode.")
    parser.add_argument("--tg-host", default=None, help="TigerGraph Savanna HTTPS host.")
    parser.add_argument("--tg-graph", default=None, help="TigerGraph graph name.")
    parser.add_argument("--tg-token", default=None, help="TigerGraph bearer token.")
    parser.add_argument("--tg-secret", default=None, help="TigerGraph secret for token exchange.")
    parser.add_argument("--tg-port", type=int, default=None, help="TigerGraph port (default 443).")
    parser.add_argument("--sqlite-path", default=None, help="SQLite file path (default :memory:).")


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="tigermem",
        description="TigerMem — TigerGraph-native temporal context & knowledge graph CLI.",
    )
    _add_global_flags(parser)
    sub = parser.add_subparsers(dest="command", required=True)

    # doctor
    sub.add_parser("doctor", help="Verify configuration, store connectivity, and schema status.")

    # init
    p_init = sub.add_parser("init", help="Write a .env template for TigerMem.")
    p_init.add_argument("--path", default=".env", help="Target env file path.")
    p_init.add_argument("--force", action="store_true", help="Overwrite existing file.")
    p_init.add_argument("--dry-run", action="store_true", help="Print output without writing.")

    # install
    p_install = sub.add_parser("install", help="Install TigerMem MCP configuration for an AI coding agent.")
    p_install.add_argument("agent", choices=SUPPORTED_AGENTS, help="Target agent.")
    p_install.add_argument("--tools", choices=VALID_TOOL_MODES, default="read", help="MCP tool exposure mode.")
    p_install.add_argument("--config-path", default=None, help="Override target MCP config path.")
    p_install.add_argument("--dry-run", action="store_true", help="Print config snippet without writing.")

    # insert
    p_insert = sub.add_parser("insert", help="Ingest text or structured facts into the graph.")
    insert_sub = p_insert.add_subparsers(dest="insert_kind", required=True)
    p_it = insert_sub.add_parser("text", help="Ingest unstructured text.")
    p_it.add_argument("--source-id", required=True, help="Stable source ID.")
    p_it.add_argument("--text", default=None, help="Text content (or read from --file).")
    p_it.add_argument("--file", default=None, help="Read text from file path.")
    p_it.add_argument("--event-time", default=None, help="ISO event timestamp.")
    p_it.add_argument("--chunking", choices=("tokens", "markdown"), default="tokens")
    p_it.add_argument("--force", action="store_true")
    p_it.add_argument("--replace-source", action="store_true")
    p_if = insert_sub.add_parser("facts", help="Ingest structured JSON facts.")
    p_if.add_argument("--json", required=True, help="JSON object with entities/relations/preferences/decisions.")

    # retrieve
    p_ret = sub.add_parser("retrieve", help="Retrieve source passages and graph facts.")
    p_ret.add_argument("query", help="Query text.")
    p_ret.add_argument("--depth", type=int, default=2)
    p_ret.add_argument("--max-nodes", type=int, default=50)
    p_ret.add_argument("--budget-tokens", type=int, default=2000)
    p_ret.add_argument("--as-of", default=None)
    p_ret.add_argument("--known-at", default=None)
    p_ret.add_argument("--explain", action="store_true")

    # search
    p_search = sub.add_parser("search", help="Search entities and/or passages.")
    p_search.add_argument("query", help="Search query.")
    p_search.add_argument("--limit", type=int, default=20)

    # diff
    p_diff = sub.add_parser("diff", help="Show graph changes in a time window.")
    p_diff.add_argument("--since", default=None)
    p_diff.add_argument("--until", default=None)
    p_diff.add_argument("--entity", default=None)
    p_diff.add_argument("--timeline", action="store_true")
    p_diff.add_argument("--limit", type=int, default=50)

    # entity
    p_ent = sub.add_parser("entity", help="Entity operations.")
    ent_sub = p_ent.add_subparsers(dest="action", required=True)
    for act in ("get", "delete", "evidence"):
        sp = ent_sub.add_parser(act)
        sp.add_argument("id")
    p_el = ent_sub.add_parser("list")
    p_el.add_argument("--type", default=None)
    p_el.add_argument("--limit", type=int, default=50)
    p_ef = ent_sub.add_parser("find")
    p_ef.add_argument("query")
    p_ef.add_argument("--type", default=None)
    p_ef.add_argument("--limit", type=int, default=20)
    p_ec = ent_sub.add_parser("create")
    p_ec.add_argument("--type", required=True)
    p_ec.add_argument("--name", required=True)
    p_ec.add_argument("--properties", default=None)
    p_eu = ent_sub.add_parser("update")
    p_eu.add_argument("id")
    p_eu.add_argument("--properties", required=True)
    p_er = ent_sub.add_parser("retype")
    p_er.add_argument("id")
    p_er.add_argument("--type", required=True)
    ent_sub.add_parser("merges")
    p_em = ent_sub.add_parser("merge")
    p_em.add_argument("survivor_id")
    p_em.add_argument("absorbed_id")
    p_em.add_argument("--note", default=None)
    p_eum = ent_sub.add_parser("unmerge")
    p_eum.add_argument("merge_id")

    # relation
    p_rel = sub.add_parser("relation", help="Relation operations.")
    rel_sub = p_rel.add_subparsers(dest="action", required=True)
    for act in ("get", "versions", "evidence", "delete"):
        sp = rel_sub.add_parser(act)
        sp.add_argument("id")
    p_rl = rel_sub.add_parser("list")
    p_rl.add_argument("--type", default=None)
    p_rl.add_argument("--from-entity", default=None)
    p_rl.add_argument("--to-entity", default=None)
    p_rl.add_argument("--limit", type=int, default=50)
    p_rc = rel_sub.add_parser("create")
    p_rc.add_argument("--from-entity", required=True)
    p_rc.add_argument("--type", required=True)
    p_rc.add_argument("--to-entity", required=True)
    p_rc.add_argument("--properties", default=None)
    p_rc.add_argument("--event-time", default=None)
    p_ru = rel_sub.add_parser("update")
    p_ru.add_argument("id")
    p_ru.add_argument("--properties", required=True)
    p_rcor = rel_sub.add_parser("correct")
    p_rcor.add_argument("id")
    p_rcor.add_argument("--properties", required=True)
    p_rend = rel_sub.add_parser("end")
    p_rend.add_argument("id")
    p_rend.add_argument("--at", default=None)
    p_rcert = rel_sub.add_parser("certify")
    p_rcert.add_argument("id")
    p_rcert.add_argument("--by", default="cli")

    # preference
    p_pref = sub.add_parser("preference", help="Preference operations.")
    pref_sub = p_pref.add_subparsers(dest="action", required=True)
    for act in ("get", "versions", "delete"):
        sp = pref_sub.add_parser(act)
        sp.add_argument("id")
    p_pl = pref_sub.add_parser("list")
    p_pl.add_argument("--subject-entity", default=None)
    p_pl.add_argument("--limit", type=int, default=50)
    p_pc = pref_sub.add_parser("create")
    p_pc.add_argument("--json", required=True)
    p_pu = pref_sub.add_parser("update")
    p_pu.add_argument("id")
    p_pu.add_argument("--json", required=True)

    # decision
    p_dec = sub.add_parser("decision", help="Decision trace operations.")
    dec_sub = p_dec.add_subparsers(dest="action", required=True)
    for act in ("get", "delete"):
        sp = dec_sub.add_parser(act)
        sp.add_argument("id")
    p_dl = dec_sub.add_parser("list")
    p_dl.add_argument("--actor-entity", default=None)
    p_dl.add_argument("--status", default=None)
    p_dl.add_argument("--limit", type=int, default=50)
    p_dc = dec_sub.add_parser("create")
    p_dc.add_argument("--json", required=True)
    p_du = dec_sub.add_parser("update")
    p_du.add_argument("id")
    p_du.add_argument("--json", required=True)

    # source
    p_src = sub.add_parser("source", help="Source operations.")
    src_sub = p_src.add_subparsers(dest="action", required=True)
    p_sl = src_sub.add_parser("list")
    p_sl.add_argument("--limit", type=int, default=50)
    p_sv = src_sub.add_parser("versions")
    p_sv.add_argument("source_id")
    p_sf = src_sub.add_parser("forget")
    p_sf.add_argument("source_id")
    p_sf.add_argument("--mode", choices=("retire", "erase"), default="retire")
    p_sf.add_argument("--dry-run", action="store_true")

    # maintenance
    p_mnt = sub.add_parser("maintenance", help="Maintenance operations.")
    mnt_sub = p_mnt.add_subparsers(dest="action", required=True)
    p_md = mnt_sub.add_parser("decay")
    p_md.add_argument("--half-life-days", type=float, default=30.0)
    p_mp = mnt_sub.add_parser("prune")
    p_mp.add_argument("--older-than", default=None)
    p_mp.add_argument("--min-relevance", type=float, default=None)
    p_mp.add_argument("--orphaned", action="store_true")
    p_mp.add_argument("--max-delete", type=int, default=100)
    p_mp.add_argument("--dry-run", action="store_true")
    mnt_sub.add_parser("duplicate-entities")
    p_mdd = mnt_sub.add_parser("dedupe")
    p_mdd.add_argument("--dry-run", action="store_true")
    p_mrt = mnt_sub.add_parser("rename-type")
    p_mrt.add_argument("old_type")
    p_mrt.add_argument("new_type")
    p_mma = mnt_sub.add_parser("migrate-attributes")
    p_mma.add_argument("--json", required=True)
    mnt_sub.add_parser("doctor")

    # export-typed-schema
    p_ets = sub.add_parser(
        "export-typed-schema",
        help="Export a TBox schema as native typed TigerGraph GSQL DDL + loading job.",
    )
    p_ets.add_argument("--schema-file", default=None, help="Path to a JSON TBox schema file.")
    p_ets.add_argument("--schema-json", default=None, help="Inline JSON TBox schema object.")
    p_ets.add_argument("--graph-name", default="TigerMemTyped", help="Target TigerGraph graph name.")
    p_ets.add_argument("--job-name", default="load_tigermem_projection", help="GSQL loading job name.")
    p_ets.add_argument("--vector-dim", type=int, default=None, help="Optional TigerVector embedding dimension.")
    p_ets.add_argument("--output-dir", default=None, help="Write generated .gsql files to this directory.")
    p_ets.add_argument("--no-reverse-edges", action="store_true", help="Omit REVERSE_EDGE declarations.")

    # mcp
    p_mcp = sub.add_parser("mcp", help="Run the TigerMem MCP server over stdio.")
    p_mcp.add_argument("--tools", choices=VALID_TOOL_MODES, default=None, help="Expose read-only or write tools.")

    return parser


def _dispatch_insert(args: argparse.Namespace, client: Any) -> Any:
    if args.insert_kind == "text":
        text = args.text
        if text is None and args.file:
            text = Path(args.file).read_text(encoding="utf-8")
        if text is None:
            raise ValueError("Provide either --text or --file")
        return client.insert.text(
            text,
            source_id=args.source_id,
            event_time=args.event_time,
            chunking=args.chunking,
            force=args.force,
            replace_source=args.replace_source,
        )
    return client.insert.facts(**_parse_json_arg(args.json, default={}))


def _dispatch_retrieve(args: argparse.Namespace, client: Any) -> Any:
    return client.retrieve(
        args.query,
        depth=args.depth,
        max_nodes=args.max_nodes,
        budget_tokens=args.budget_tokens,
        as_of=args.as_of,
        known_at=args.known_at,
        explain=args.explain,
    )


def _dispatch_search(args: argparse.Namespace, client: Any) -> Any:
    return client.search(args.query, limit=args.limit)


def _dispatch_diff(args: argparse.Namespace, client: Any) -> Any:
    return client.diff(
        since=args.since,
        until=args.until,
        entity=args.entity,
        timeline=args.timeline,
        limit=args.limit,
    )


def _dispatch_entity(args: argparse.Namespace, client: Any) -> Any:
    res = client.entities
    if args.action == "get":
        return res.get(args.id)
    if args.action == "list":
        return res.list(type=args.type, limit=args.limit)
    if args.action == "find":
        return res.find(args.query, type=args.type, limit=args.limit)
    if args.action == "create":
        return res.create(
            type=args.type,
            name=args.name,
            properties=_parse_json_arg(args.properties, default={}),
        )
    if args.action == "update":
        return res.update(args.id, properties=_parse_json_arg(args.properties))
    if args.action == "retype":
        return res.retype(args.id, type=args.type)
    if args.action == "delete":
        return res.delete(args.id)
    if args.action == "evidence":
        return res.evidence(args.id)
    if args.action == "merges":
        return res.merges()
    if args.action == "merge":
        return res.merge(args.survivor_id, args.absorbed_id, note=args.note)
    if args.action == "unmerge":
        return res.unmerge(args.merge_id)
    raise ValueError("Unsupported command: entity")


def _dispatch_relation(args: argparse.Namespace, client: Any) -> Any:
    res = client.relations
    if args.action == "get":
        return res.get(args.id)
    if args.action == "list":
        return res.list(
            type=args.type,
            from_entity=args.from_entity,
            to_entity=args.to_entity,
            limit=args.limit,
        )
    if args.action == "versions":
        return res.versions(args.id)
    if args.action == "evidence":
        return res.evidence(args.id)
    if args.action == "create":
        return res.create(
            from_entity=args.from_entity,
            type=args.type,
            to_entity=args.to_entity,
            properties=_parse_json_arg(args.properties, default={}),
            event_time=args.event_time,
        )
    if args.action == "update":
        return res.update(args.id, properties=_parse_json_arg(args.properties))
    if args.action == "correct":
        return res.correct(args.id, properties=_parse_json_arg(args.properties))
    if args.action == "end":
        return res.end(args.id, at=args.at)
    if args.action == "certify":
        return res.certify(args.id, by=args.by)
    if args.action == "delete":
        return res.delete(args.id)
    raise ValueError("Unsupported command: relation")


def _dispatch_preference(args: argparse.Namespace, client: Any) -> Any:
    res = client.preferences
    if args.action == "get":
        return res.get(args.id)
    if args.action == "list":
        return res.list(subject_entity=args.subject_entity, limit=args.limit)
    if args.action == "versions":
        return res.versions(args.id)
    if args.action == "create":
        return res.create(**_parse_json_arg(args.json))
    if args.action == "update":
        return res.update(args.id, **_parse_json_arg(args.json))
    if args.action == "delete":
        return res.delete(args.id)
    raise ValueError("Unsupported command: preference")


def _dispatch_decision(args: argparse.Namespace, client: Any) -> Any:
    res = client.decisions
    if args.action == "get":
        return res.get(args.id)
    if args.action == "list":
        return res.list(actor_entity=args.actor_entity, status=args.status, limit=args.limit)
    if args.action == "create":
        return res.create(**_parse_json_arg(args.json))
    if args.action == "update":
        return res.update(args.id, **_parse_json_arg(args.json))
    if args.action == "delete":
        return res.delete(args.id)
    raise ValueError("Unsupported command: decision")


def _dispatch_source(args: argparse.Namespace, client: Any) -> Any:
    res = client.sources
    if args.action == "list":
        return res.list(limit=args.limit)
    if args.action == "versions":
        return res.versions(args.source_id)
    if args.action == "forget":
        return res.forget(args.source_id, mode=args.mode, dry_run=args.dry_run)
    raise ValueError("Unsupported command: source")


def _dispatch_maintenance(args: argparse.Namespace, client: Any) -> Any:
    res = client.maintenance
    if args.action == "decay":
        return res.decay(half_life_days=args.half_life_days)
    if args.action == "prune":
        return res.prune(
            older_than=args.older_than,
            min_relevance=args.min_relevance,
            orphaned=args.orphaned,
            max_delete=args.max_delete,
            dry_run=args.dry_run,
        )
    if args.action == "duplicate-entities":
        return res.duplicate_entities()
    if args.action == "dedupe":
        return res.dedupe(dry_run=args.dry_run)
    if args.action == "rename-type":
        return res.rename_type(args.old_type, args.new_type)
    if args.action == "migrate-attributes":
        return res.migrate_attributes(**_parse_json_arg(args.json))
    if args.action == "doctor":
        return res.doctor()
    raise ValueError("Unsupported command: maintenance")


_RESOURCE_DISPATCH = {
    "insert": _dispatch_insert,
    "retrieve": _dispatch_retrieve,
    "search": _dispatch_search,
    "diff": _dispatch_diff,
    "entity": _dispatch_entity,
    "relation": _dispatch_relation,
    "preference": _dispatch_preference,
    "decision": _dispatch_decision,
    "source": _dispatch_source,
    "maintenance": _dispatch_maintenance,
}


def _dispatch_resource(args: argparse.Namespace, client: Any) -> Any:
    handler = _RESOURCE_DISPATCH.get(args.command)
    if handler is None:
        raise ValueError(f"Unsupported command: {args.command}")
    return handler(args, client)


def _cmd_export_typed_schema(args: argparse.Namespace, settings: GraphSettings) -> int:
    tbox: Any = None
    if args.schema_file:
        tbox = json.loads(Path(args.schema_file).read_text(encoding="utf-8"))
    elif args.schema_json:
        tbox = json.loads(args.schema_json)
    else:
        tbox = asyncio.run(_with_client(settings, lambda client: client.load_schema()))
        if tbox is None:
            print(
                "No schema found in namespace; pass --schema-file or --schema-json.",
                file=sys.stderr,
            )
            return 1

    if args.output_dir:
        paths = export_typed_schema_to_files(
            tbox,
            args.output_dir,
            graph_name=args.graph_name,
            job_name=args.job_name,
            vector_dim=args.vector_dim,
        )
        _emit({k: str(v) for k, v in paths.items()})
        return 0

    exported = export_typed_schema(
        tbox,
        graph_name=args.graph_name,
        job_name=args.job_name,
        vector_dim=args.vector_dim,
        include_reverse_edges=not args.no_reverse_edges,
    )
    print(exported.combined_gsql())
    return 0


def main(argv: Sequence[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    try:
        settings = _settings_from_args(args)
    except ValueError as exc:
        print(f"Configuration error: {exc}", file=sys.stderr)
        return 2

    if args.command == "doctor":
        return _cmd_doctor(settings)
    if args.command == "init":
        return _cmd_init(args, settings)
    if args.command == "install":
        return _cmd_install(args, settings)
    if args.command == "export-typed-schema":
        try:
            return _cmd_export_typed_schema(args, settings)
        except Exception as exc:
            print(f"Error: {redact_secrets(str(exc), settings)}", file=sys.stderr)
            return 1
    if args.command == "mcp":
        include_write = settings.mcp_tools in {"write", "all"}
        run_stdio_server(settings=settings, include_write=include_write)
        return 0

    try:
        result = asyncio.run(_with_client(settings, lambda client: _dispatch_resource(args, client)))
    except Exception as exc:
        print(f"Error: {redact_secrets(str(exc), settings)}", file=sys.stderr)
        return 1

    _emit(result)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
