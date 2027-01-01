"""Tests for incremental folder sync and workspace path containment."""

from __future__ import annotations

import asyncio
import os
import sys
import tempfile
import unittest
from pathlib import Path

SRC_DIR = Path(__file__).resolve().parents[1] / "src"
if str(SRC_DIR) not in sys.path:
    sys.path.insert(0, str(SRC_DIR))

from tigermem.sync import (  # noqa: E402
    PathContainmentError,
    SyncState,
    content_hash,
    normalize_text,
    resolve_within_workspace,
    sync_folder,
    sync_folder_async,
)


class TestSync(unittest.TestCase):
    def test_normalize_and_hash_ignore_line_endings_and_bom(self) -> None:
        a = "\ufeffHello\r\nWorld\r\n"
        b = "Hello\nWorld\n"
        c = "Hello\rWorld\r"
        self.assertEqual(normalize_text(a), b)
        self.assertEqual(content_hash(a), content_hash(b))
        self.assertEqual(content_hash(b), content_hash(c))
        self.assertEqual(len(content_hash(b)), 24)  # blake2b-96 = 12 bytes = 24 hex chars

    def test_incremental_add_unchanged_update_and_remove_missing(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / "notes.md").write_text("# Notes\nFirst version.\n", encoding="utf-8")
            sub = root / "docs"
            sub.mkdir()
            (sub / "arch.txt").write_text("Architecture overview.\n", encoding="utf-8")
            (root / "ignored.py").write_text("print('skip')\n", encoding="utf-8")
            git_dir = root / ".git"
            git_dir.mkdir()
            (git_dir / "config.md").write_text("should be excluded\n", encoding="utf-8")

            ingested: list[tuple[str, str]] = []
            removed: list[tuple[str, str]] = []

            def ingest_fn(text: str, *, source_id: str, metadata: dict, replace_source: bool) -> None:
                self.assertTrue(replace_source)
                self.assertIn("content_hash", metadata)
                ingested.append((source_id, text))

            def remove_fn(source_id: str, *, mode: str = "retire") -> None:
                removed.append((source_id, mode))

            state_path = root / ".tigermem-sync.json"

            # First sync: adds 2 files.
            r1 = sync_folder(root, ingest_fn=ingest_fn, remove_fn=remove_fn, state_path=state_path)
            self.assertEqual(r1.added, ["docs/arch.txt", "notes.md"])
            self.assertEqual(r1.updated, [])
            self.assertEqual(r1.removed, [])
            self.assertEqual(len(ingested), 2)
            self.assertTrue(state_path.exists())

            # Second sync with CRLF change only: still unchanged!
            (root / "notes.md").write_bytes(b"\xef\xbb\xbf# Notes\r\nFirst version.\r\n")
            ingested.clear()
            r2 = sync_folder(root, ingest_fn=ingest_fn, remove_fn=remove_fn, state_path=state_path)
            self.assertEqual(r2.added, [])
            self.assertEqual(r2.updated, [])
            self.assertEqual(r2.unchanged, ["docs/arch.txt", "notes.md"])
            self.assertEqual(ingested, [])

            # Modify one file, delete another, preview with dry_run first.
            (root / "notes.md").write_text("# Notes\nSecond version.\n", encoding="utf-8")
            (sub / "arch.txt").unlink()
            dry = sync_folder(
                root,
                ingest_fn=ingest_fn,
                remove_fn=remove_fn,
                state_path=state_path,
                remove_missing=True,
                dry_run=True,
            )
            self.assertTrue(dry.dry_run)
            self.assertEqual(dry.updated, ["notes.md"])
            self.assertEqual(dry.removed, ["docs/arch.txt"])
            self.assertEqual(ingested, [])
            self.assertEqual(removed, [])

            # Real sync applies update and retirement.
            r3 = sync_folder(
                root,
                ingest_fn=ingest_fn,
                remove_fn=remove_fn,
                state_path=state_path,
                remove_missing=True,
            )
            self.assertEqual(r3.updated, ["notes.md"])
            self.assertEqual(r3.removed, ["docs/arch.txt"])
            self.assertEqual(len(ingested), 1)
            self.assertEqual(ingested[0][0], "file:notes.md")
            self.assertEqual(removed, [("file:docs/arch.txt", "retire")])

            reloaded = SyncState.load(state_path, workspace=root)
            self.assertEqual(list(reloaded.files.keys()), ["notes.md"])

    def test_async_client_interface(self) -> None:
        calls: list[tuple[str, str]] = []

        class _Insert:
            async def text(self, text: str, *, source_id: str, replace_source: bool = False) -> None:
                calls.append(("insert", source_id))

        class _Sources:
            async def forget(self, source_id: str, *, mode: str = "retire") -> None:
                calls.append(("forget", source_id))

        class _Client:
            insert = _Insert()
            sources = _Sources()

        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / "a.md").write_text("alpha\n", encoding="utf-8")
            res1 = asyncio.run(sync_folder_async(root, client=_Client()))
            self.assertEqual(res1.added, ["a.md"])
            (root / "a.md").unlink()
            res2 = asyncio.run(sync_folder_async(root, client=_Client(), state=res1.state, remove_missing=True))
            self.assertEqual(res2.removed, ["a.md"])
            self.assertEqual(calls, [("insert", "file:a.md"), ("forget", "file:a.md")])

    def test_path_containment_rejects_traversal_absolute_nul_and_symlink_escape(self) -> None:
        with tempfile.TemporaryDirectory() as tmp, tempfile.TemporaryDirectory() as outside_tmp:
            root = Path(tmp)
            outside = Path(outside_tmp)
            secret = outside / "secret.md"
            secret.write_text("top secret\n", encoding="utf-8")

            # Direct relative traversal.
            with self.assertRaises(PathContainmentError) as ctx:
                resolve_within_workspace("../escape.md", root)
            self.assertEqual(ctx.exception.code, "path_outside_workspace")

            # Absolute path outside workspace.
            with self.assertRaises(PathContainmentError):
                resolve_within_workspace(secret, root)

            # NUL byte rejection.
            with self.assertRaises(PathContainmentError):
                resolve_within_workspace("notes.md\x00.txt", root)

            # Valid nested path passes.
            valid = resolve_within_workspace("sub/doc.md", root)
            self.assertEqual(valid, (root / "sub" / "doc.md").resolve())

            # Symlink pointing outside workspace is rejected & skipped during scan.
            link = root / "leak.md"
            os.symlink(secret, link)
            with self.assertRaises(PathContainmentError):
                resolve_within_workspace(link, root)

            (root / "safe.md").write_text("ok\n", encoding="utf-8")
            res = sync_folder(root, dry_run=True)
            self.assertEqual(res.added, ["safe.md"])
            self.assertEqual(res.skipped_outside_workspace, ["leak.md"])

            # Passing a folder outside workspace_root is rejected.
            with self.assertRaises(PathContainmentError):
                sync_folder(outside, workspace_root=root, dry_run=True)


if __name__ == "__main__":
    unittest.main()
