"""Incremental folder synchronization for TigerMem.

Provides glob-based scanning, line-ending-normalized content-hash diffing,
optional ``remove_missing`` retirement, ``dry_run`` previews, and strict
workspace path containment security (rejecting path traversal and symlink escapes).
"""

from __future__ import annotations

import asyncio
import fnmatch
import inspect
import json
import os
import unicodedata
from dataclasses import asdict, dataclass, field
from pathlib import Path, PurePosixPath
from typing import Any, Callable, Mapping, Sequence

from .ids import content_hash as _blake2b96_hex

DEFAULT_GLOBS: tuple[str, ...] = ("**/*.md", "**/*.txt")
DEFAULT_EXCLUDES: tuple[str, ...] = (
    ".git/**",
    ".hg/**",
    ".svn/**",
    "node_modules/**",
    "__pycache__/**",
    ".venv/**",
    "venv/**",
    "dist/**",
    "build/**",
    ".pytest_cache/**",
    ".mypy_cache/**",
    ".ruff_cache/**",
)


class PathContainmentError(ValueError):
    """Raised when a path escapes its configured workspace root."""

    code: str = "path_outside_workspace"

    def __init__(self, message: str, *, path: str | None = None, field: str = "path") -> None:
        super().__init__(message)
        self.path = path
        self.field = field
        self.hint = (
            "Provide a path that resolves inside the configured workspace root "
            "without parent directory traversal ('..') or external symlinks."
        )
        self.retryable = False


@dataclass(frozen=True)
class SyncFileEntry:
    """Tracked metadata for a synchronized file."""

    rel_path: str
    source_id: str
    content_hash: str
    size_bytes: int
    mtime_ns: int


@dataclass
class SyncState:
    """Persistent state map from normalized relative POSIX path to entry."""

    workspace: str
    files: dict[str, SyncFileEntry] = field(default_factory=dict)

    def to_dict(self) -> dict[str, Any]:
        return {
            "workspace": self.workspace,
            "files": {k: asdict(v) for k, v in sorted(self.files.items())},
        }

    @classmethod
    def from_dict(cls, data: Mapping[str, Any]) -> SyncState:
        workspace = str(data.get("workspace", ""))
        raw_files = data.get("files", {})
        files: dict[str, SyncFileEntry] = {}
        if isinstance(raw_files, Mapping):
            for key, value in raw_files.items():
                if not isinstance(value, Mapping):
                    continue
                files[str(key)] = SyncFileEntry(
                    rel_path=str(value.get("rel_path", key)),
                    source_id=str(value.get("source_id", f"file:{key}")),
                    content_hash=str(value.get("content_hash", "")),
                    size_bytes=int(value.get("size_bytes", 0)),
                    mtime_ns=int(value.get("mtime_ns", 0)),
                )
        return cls(workspace=workspace, files=files)

    def save(self, path: str | Path) -> None:
        target = Path(path)
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(json.dumps(self.to_dict(), indent=2, sort_keys=True) + "\n", encoding="utf-8")

    @classmethod
    def load(cls, path: str | Path, *, workspace: str | Path) -> SyncState:
        target = Path(path)
        if not target.exists():
            return cls(workspace=str(Path(workspace).resolve()))
        data = json.loads(target.read_text(encoding="utf-8"))
        return cls.from_dict(data)


@dataclass(frozen=True)
class SyncAction:
    """Single planned or executed synchronization action."""

    action: str  # "added" | "updated" | "unchanged" | "removed"
    rel_path: str
    source_id: str
    content_hash: str | None = None
    previous_hash: str | None = None


@dataclass
class SyncResult:
    """Summary returned by :func:`sync_folder` and :func:`sync_folder_async`."""

    workspace: str
    dry_run: bool
    added: list[str] = field(default_factory=list)
    updated: list[str] = field(default_factory=list)
    unchanged: list[str] = field(default_factory=list)
    removed: list[str] = field(default_factory=list)
    skipped_outside_workspace: list[str] = field(default_factory=list)
    errors: list[dict[str, str]] = field(default_factory=list)
    actions: list[SyncAction] = field(default_factory=list)
    state: SyncState | None = None

    @property
    def changed_count(self) -> int:
        return len(self.added) + len(self.updated) + len(self.removed)

    def to_dict(self) -> dict[str, Any]:
        return {
            "workspace": self.workspace,
            "dry_run": self.dry_run,
            "added": list(self.added),
            "updated": list(self.updated),
            "unchanged": list(self.unchanged),
            "removed": list(self.removed),
            "skipped_outside_workspace": list(self.skipped_outside_workspace),
            "errors": list(self.errors),
            "actions": [asdict(a) for a in self.actions],
        }


def normalize_text(text: str) -> str:
    """Strip leading UTF-8 BOM, normalize CRLF/CR to LF, and apply NFC."""
    if text.startswith("\ufeff"):
        text = text[1:]
    text = text.replace("\r\n", "\n").replace("\r", "\n")
    return unicodedata.normalize("NFC", text)


def content_hash(text: str) -> str:
    """Deterministic BLAKE2b-96 hex digest (24 chars) reusing ``ids.content_hash``."""
    normalized = normalize_text(text)
    return _blake2b96_hex(normalized.encode("utf-8"))


def resolve_within_workspace(
    candidate: str | Path,
    workspace: str | Path,
    *,
    field: str = "path",
) -> Path:
    """Resolve ``candidate`` and guarantee it stays strictly inside ``workspace``.

    Rejects NUL bytes, ``..`` escapes, absolute paths outside the root, and
    symlinks whose resolved target leaves ``workspace``.
    """
    raw = os.fspath(candidate)
    if "\x00" in raw:
        raise PathContainmentError("Path contains NUL byte.", path=raw, field=field)

    root = Path(workspace).resolve(strict=False)
    cand_path = Path(raw)
    joined = cand_path if cand_path.is_absolute() else root / cand_path
    resolved = joined.resolve(strict=False)

    try:
        resolved.relative_to(root)
    except ValueError as exc:
        raise PathContainmentError(
            f"Path '{raw}' resolves outside workspace '{root}'.",
            path=raw,
            field=field,
        ) from exc

    return resolved


def _matches_any(rel_posix: str, patterns: Sequence[str]) -> bool:
    """Match a POSIX relative path against glob patterns including ``**/``."""
    pure = PurePosixPath(rel_posix)
    for pattern in patterns:
        pat = pattern.replace("\\", "/")
        if fnmatch.fnmatch(rel_posix, pat):
            return True
        if pure.match(pat):
            return True
        if pat.startswith("**/"):
            tail = pat[3:]
            if fnmatch.fnmatch(rel_posix, tail) or pure.match(tail):
                return True
        if pat.endswith("/**"):
            prefix = pat[:-3]
            if rel_posix == prefix or rel_posix.startswith(prefix + "/"):
                return True
    return False


def _default_source_id(rel_posix: str, prefix: str = "file:") -> str:
    return f"{prefix}{unicodedata.normalize('NFC', rel_posix)}"


def scan_folder(
    workspace: str | Path,
    *,
    globs: Sequence[str] = DEFAULT_GLOBS,
    exclude_globs: Sequence[str] = DEFAULT_EXCLUDES,
    source_prefix: str = "file:",
    follow_symlinks: bool = False,
) -> tuple[list[tuple[str, Path, str, str, int, int]], list[str]]:
    """Scan ``workspace`` for matching files inside the workspace boundary.

    Returns ``(entries, skipped_outside_workspace)`` where each entry is
    ``(rel_posix, resolved_path, source_id, digest, size_bytes, mtime_ns)``.
    """
    root = Path(workspace).resolve(strict=True)
    if not root.is_dir():
        raise NotADirectoryError(f"Workspace path is not a directory: {root}")

    entries: list[tuple[str, Path, str, str, int, int]] = []
    skipped: list[str] = []

    for dirpath, dirnames, filenames in os.walk(root, followlinks=follow_symlinks):
        cur_dir = Path(dirpath)
        # Prune excluded directories in-place for speed.
        kept_dirs: list[str] = []
        for dname in sorted(dirnames):
            rel_dir = (cur_dir / dname).relative_to(root).as_posix()
            if _matches_any(rel_dir, exclude_globs) or _matches_any(rel_dir + "/", exclude_globs):
                continue
            kept_dirs.append(dname)
        dirnames[:] = kept_dirs

        for fname in sorted(filenames):
            fpath = cur_dir / fname
            rel_posix = fpath.relative_to(root).as_posix()
            if _matches_any(rel_posix, exclude_globs):
                continue
            if not _matches_any(rel_posix, globs):
                continue

            try:
                resolved = resolve_within_workspace(fpath, root, field="file")
            except PathContainmentError:
                skipped.append(rel_posix)
                continue

            if not resolved.is_file():
                continue

            raw_text = resolved.read_text(encoding="utf-8", errors="replace")
            stat = resolved.stat()
            digest = content_hash(raw_text)
            source_id = _default_source_id(rel_posix, source_prefix)
            entries.append((rel_posix, resolved, source_id, digest, stat.st_size, stat.st_mtime_ns))

    entries.sort(key=lambda item: item[0])
    return entries, skipped


def _resolve_callbacks(
    client: Any | None,
    ingest_fn: Callable[..., Any] | None,
    remove_fn: Callable[..., Any] | None,
) -> tuple[Callable[..., Any] | None, Callable[..., Any] | None]:
    resolved_ingest = ingest_fn
    resolved_remove = remove_fn

    if client is not None:
        if resolved_ingest is None and hasattr(client, "insert") and hasattr(client.insert, "text"):
            resolved_ingest = client.insert.text
        if resolved_remove is None and hasattr(client, "sources") and hasattr(client.sources, "forget"):
            resolved_remove = client.sources.forget

    return resolved_ingest, resolved_remove


async def _maybe_await(value: Any) -> Any:
    if inspect.isawaitable(value):
        return await value
    return value


def _call_ingest_kwargs(fn: Callable[..., Any], *, text: str, source_id: str, rel_path: str, digest: str) -> dict[str, Any]:
    """Build keyword arguments matching ``insert.text`` or custom callback."""
    sig = inspect.signature(fn)
    params = sig.parameters
    has_var_kw = any(p.kind == inspect.Parameter.VAR_KEYWORD for p in params.values())
    kwargs: dict[str, Any] = {"source_id": source_id}
    if has_var_kw or "metadata" in params:
        kwargs["metadata"] = {"path": rel_path, "content_hash": digest}
    if has_var_kw or "replace_source" in params:
        kwargs["replace_source"] = True
    return kwargs


async def sync_folder_async(
    folder: str | Path,
    *,
    client: Any | None = None,
    ingest_fn: Callable[..., Any] | None = None,
    remove_fn: Callable[..., Any] | None = None,
    state: SyncState | None = None,
    state_path: str | Path | None = None,
    globs: Sequence[str] = DEFAULT_GLOBS,
    exclude_globs: Sequence[str] = DEFAULT_EXCLUDES,
    source_prefix: str = "file:",
    remove_missing: bool = False,
    dry_run: bool = False,
    max_file_bytes: int | None = None,
    workspace_root: str | Path | None = None,
) -> SyncResult:
    """Incrementally synchronize matching files in ``folder`` into TigerMem (async).

    If ``workspace_root`` is supplied, ``folder`` itself is validated to reside
    inside ``workspace_root``. Every matched file (including symlinks) is always
    verified to resolve inside the effective workspace root.
    """
    if workspace_root is not None:
        effective_root = Path(workspace_root).resolve(strict=False)
        target_dir = resolve_within_workspace(folder, effective_root, field="folder")
    else:
        target_dir = Path(folder).resolve(strict=True)
        effective_root = target_dir

    if state is None and state_path is not None:
        state_file = resolve_within_workspace(state_path, effective_root, field="state_path") if workspace_root else Path(state_path)
        current_state = SyncState.load(state_file, workspace=effective_root)
    elif state is not None:
        current_state = state
        state_file = Path(state_path) if state_path is not None else None
    else:
        current_state = SyncState(workspace=str(effective_root))
        state_file = None

    resolved_ingest, resolved_remove = _resolve_callbacks(client, ingest_fn, remove_fn)

    scanned, skipped = scan_folder(
        target_dir,
        globs=globs,
        exclude_globs=exclude_globs,
        source_prefix=source_prefix,
        follow_symlinks=False,
    )

    result = SyncResult(
        workspace=str(target_dir),
        dry_run=dry_run,
        skipped_outside_workspace=skipped,
    )

    next_files: dict[str, SyncFileEntry] = dict(current_state.files)
    seen_paths: set[str] = set()

    for rel_posix, resolved_path, source_id, digest, size_bytes, mtime_ns in scanned:
        if max_file_bytes is not None and size_bytes > max_file_bytes:
            result.errors.append(
                {
                    "path": rel_posix,
                    "code": "file_too_large",
                    "error": f"File exceeds max_file_bytes ({size_bytes} > {max_file_bytes}).",
                }
            )
            continue

        seen_paths.add(rel_posix)
        prev = current_state.files.get(rel_posix)

        if prev is not None and prev.content_hash == digest:
            result.unchanged.append(rel_posix)
            result.actions.append(
                SyncAction(
                    action="unchanged",
                    rel_path=rel_posix,
                    source_id=source_id,
                    content_hash=digest,
                    previous_hash=prev.content_hash,
                )
            )
            continue

        action_kind = "added" if prev is None else "updated"
        if not dry_run and resolved_ingest is not None:
            raw_text = normalize_text(resolved_path.read_text(encoding="utf-8", errors="replace"))
            kwargs = _call_ingest_kwargs(
                resolved_ingest,
                text=raw_text,
                source_id=source_id,
                rel_path=rel_posix,
                digest=digest,
            )
            await _maybe_await(resolved_ingest(raw_text, **kwargs))

        if action_kind == "added":
            result.added.append(rel_posix)
        else:
            result.updated.append(rel_posix)

        result.actions.append(
            SyncAction(
                action=action_kind,
                rel_path=rel_posix,
                source_id=source_id,
                content_hash=digest,
                previous_hash=prev.content_hash if prev else None,
            )
        )

        if not dry_run:
            next_files[rel_posix] = SyncFileEntry(
                rel_path=rel_posix,
                source_id=source_id,
                content_hash=digest,
                size_bytes=size_bytes,
                mtime_ns=mtime_ns,
            )

    if remove_missing:
        missing_paths = sorted(set(current_state.files.keys()) - seen_paths)
        for rel_posix in missing_paths:
            prev = current_state.files[rel_posix]
            if not dry_run and resolved_remove is not None:
                sig = inspect.signature(resolved_remove)
                params = sig.parameters
                has_var_kw = any(p.kind == inspect.Parameter.VAR_KEYWORD for p in params.values())
                if has_var_kw or "mode" in params:
                    await _maybe_await(resolved_remove(prev.source_id, mode="retire"))
                else:
                    await _maybe_await(resolved_remove(prev.source_id))

            result.removed.append(rel_posix)
            result.actions.append(
                SyncAction(
                    action="removed",
                    rel_path=rel_posix,
                    source_id=prev.source_id,
                    previous_hash=prev.content_hash,
                )
            )
            if not dry_run:
                next_files.pop(rel_posix, None)

    new_state = SyncState(workspace=str(target_dir), files=next_files)
    result.state = current_state if dry_run else new_state

    if not dry_run and state_file is not None:
        new_state.save(state_file)

    return result


def sync_folder(
    folder: str | Path,
    *,
    client: Any | None = None,
    ingest_fn: Callable[..., Any] | None = None,
    remove_fn: Callable[..., Any] | None = None,
    state: SyncState | None = None,
    state_path: str | Path | None = None,
    globs: Sequence[str] = DEFAULT_GLOBS,
    exclude_globs: Sequence[str] = DEFAULT_EXCLUDES,
    source_prefix: str = "file:",
    remove_missing: bool = False,
    dry_run: bool = False,
    max_file_bytes: int | None = None,
    workspace_root: str | Path | None = None,
) -> SyncResult:
    """Synchronous wrapper around :func:`sync_folder_async`."""
    coro = sync_folder_async(
        folder,
        client=client,
        ingest_fn=ingest_fn,
        remove_fn=remove_fn,
        state=state,
        state_path=state_path,
        globs=globs,
        exclude_globs=exclude_globs,
        source_prefix=source_prefix,
        remove_missing=remove_missing,
        dry_run=dry_run,
        max_file_bytes=max_file_bytes,
        workspace_root=workspace_root,
    )
    try:
        asyncio.get_running_loop()
    except RuntimeError:
        return asyncio.run(coro)
    raise RuntimeError("sync_folder() cannot be called inside a running event loop; use await sync_folder_async().")
