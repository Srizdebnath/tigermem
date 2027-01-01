/**
 * Incremental folder synchronization for TigerMem (TypeScript SDK).
 *
 * Matches Python `tigermem.sync` semantics:
 * - Glob scanning (`**\/*.md`, `**\/*.txt` by default) + exclude globs
 * - Line-ending & BOM normalized blake2b-96 content-hash diffing
 * - `removeMissing` retirement & `dryRun` preview
 * - Strict workspace path containment (rejects `..`, absolute escapes, NUL bytes, external symlinks)
 */

import { mkdir, readFile, readdir, realpath, stat, writeFile } from "node:fs/promises";
import path from "node:path";
import { contentHash as blake2b96Hex } from "./ids.js";

const textEncoder = new TextEncoder();

export const DEFAULT_GLOBS: readonly string[] = ["**/*.md", "**/*.txt"];
export const DEFAULT_EXCLUDES: readonly string[] = [
  ".git/**",
  ".hg/**",
  ".svn/**",
  "node_modules/**",
  "__pycache__/**",
  ".venv/**",
  "venv/**",
  "dist/**",
  "build/**",
];

export class PathContainmentError extends Error {
  readonly code = "path_outside_workspace";
  readonly path: string | undefined;
  readonly field: string;
  readonly hint =
    "Provide a path that resolves inside the configured workspace root without parent directory traversal ('..') or external symlinks.";
  readonly retryable = false;

  constructor(message: string, options?: { path?: string; field?: string }) {
    super(message);
    this.name = "PathContainmentError";
    this.path = options?.path;
    this.field = options?.field ?? "path";
  }
}

export interface SyncFileEntry {
  relPath: string;
  sourceId: string;
  contentHash: string;
  sizeBytes: number;
  mtimeMs: number;
}

export interface SyncState {
  workspace: string;
  files: Record<string, SyncFileEntry>;
}

export interface SyncAction {
  action: "added" | "updated" | "unchanged" | "removed";
  relPath: string;
  sourceId: string;
  contentHash?: string;
  previousHash?: string;
}

export interface SyncResult {
  workspace: string;
  dryRun: boolean;
  added: string[];
  updated: string[];
  unchanged: string[];
  removed: string[];
  skippedOutsideWorkspace: string[];
  errors: Array<{ path: string; code: string; error: string }>;
  actions: SyncAction[];
  state: SyncState;
}

export interface SyncFolderOptions {
  ingestFn?: (
    text: string,
    opts: {
      sourceId: string;
      metadata: { path: string; contentHash: string };
      replaceSource: boolean;
    },
  ) => Promise<void> | void;
  removeFn?: (sourceId: string, opts: { mode: "retire" }) => Promise<void> | void;
  state?: SyncState;
  statePath?: string;
  globs?: readonly string[];
  excludeGlobs?: readonly string[];
  sourcePrefix?: string;
  removeMissing?: boolean;
  dryRun?: boolean;
  maxFileBytes?: number;
  workspaceRoot?: string;
}

export function normalizeText(text: string): string {
  const withoutBom = text.startsWith("\ufeff") ? text.slice(1) : text;
  return withoutBom.replaceAll("\r\n", "\n").replaceAll("\r", "\n").normalize("NFC");
}

export function contentHash(text: string): string {
  const normalized = normalizeText(text);
  return blake2b96Hex(textEncoder.encode(normalized));
}

function toPosix(rel: string): string {
  return rel.split(path.sep).join("/");
}

function globToRegex(glob: string): RegExp {
  const normalized = glob.replaceAll("\\", "/");
  let re = "^";
  let i = 0;
  while (i < normalized.length) {
    const ch = normalized[i];
    if (ch === undefined) break;
    if (ch === "*") {
      if (normalized[i + 1] === "*") {
        if (normalized[i + 2] === "/") {
          re += "(?:.*/)?";
          i += 3;
        } else {
          re += ".*";
          i += 2;
        }
      } else {
        re += "[^/]*";
        i += 1;
      }
    } else if (ch === "?") {
      re += "[^/]";
      i += 1;
    } else if (".+^${}()|[]\\".includes(ch)) {
      re += `\\${ch}`;
      i += 1;
    } else {
      re += ch;
      i += 1;
    }
  }
  re += "$";
  return new RegExp(re);
}

export function matchesAnyGlob(relPosix: string, patterns: readonly string[]): boolean {
  for (const pattern of patterns) {
    const norm = pattern.replaceAll("\\", "/");
    if (norm.endsWith("/**")) {
      const prefix = norm.slice(0, -3);
      if (relPosix === prefix || relPosix.startsWith(`${prefix}/`)) {
        return true;
      }
    }
    if (globToRegex(norm).test(relPosix)) {
      return true;
    }
  }
  return false;
}

export async function resolveWithinWorkspace(
  candidate: string,
  workspace: string,
  field = "path",
): Promise<string> {
  if (candidate.includes("\0")) {
    throw new PathContainmentError("Path contains NUL byte.", { path: candidate, field });
  }

  let root: string;
  try {
    root = await realpath(workspace);
  } catch {
    root = path.resolve(workspace);
  }

  const joined = path.isAbsolute(candidate)
    ? path.resolve(candidate)
    : path.resolve(root, candidate);
  let resolved: string;
  try {
    resolved = await realpath(joined);
  } catch {
    resolved = joined;
  }

  const relative = path.relative(root, resolved);
  if (relative.startsWith("..") || path.isAbsolute(relative)) {
    throw new PathContainmentError(`Path '${candidate}' resolves outside workspace '${root}'.`, {
      path: candidate,
      field,
    });
  }
  return resolved;
}

export async function loadSyncState(statePath: string, workspace: string): Promise<SyncState> {
  try {
    const raw = await readFile(statePath, "utf8");
    const parsed = JSON.parse(raw) as Partial<SyncState>;
    return {
      workspace: typeof parsed.workspace === "string" ? parsed.workspace : workspace,
      files: parsed.files && typeof parsed.files === "object" ? { ...parsed.files } : {},
    };
  } catch {
    return { workspace, files: {} };
  }
}

export async function saveSyncState(statePath: string, state: SyncState): Promise<void> {
  await mkdir(path.dirname(statePath), { recursive: true });
  const sortedFiles: Record<string, SyncFileEntry> = {};
  for (const key of Object.keys(state.files).sort()) {
    const entry = state.files[key];
    if (entry !== undefined) sortedFiles[key] = entry;
  }
  await writeFile(
    statePath,
    `${JSON.stringify({ workspace: state.workspace, files: sortedFiles }, null, 2)}\n`,
    "utf8",
  );
}

interface ScannedFile {
  relPath: string;
  resolvedPath: string;
  sourceId: string;
  contentHash: string;
  sizeBytes: number;
  mtimeMs: number;
}

async function walkFolder(
  root: string,
  currentDir: string,
  globs: readonly string[],
  excludeGlobs: readonly string[],
  sourcePrefix: string,
  out: ScannedFile[],
  skipped: string[],
): Promise<void> {
  const entries = await readdir(currentDir, { withFileTypes: true });
  entries.sort((a, b) => a.name.localeCompare(b.name));

  for (const entry of entries) {
    const fullPath = path.join(currentDir, entry.name);
    const relPosix = toPosix(path.relative(root, fullPath));

    if (entry.isDirectory()) {
      if (matchesAnyGlob(relPosix, excludeGlobs) || matchesAnyGlob(`${relPosix}/`, excludeGlobs)) {
        continue;
      }
      await walkFolder(root, fullPath, globs, excludeGlobs, sourcePrefix, out, skipped);
      continue;
    }

    if (matchesAnyGlob(relPosix, excludeGlobs) || !matchesAnyGlob(relPosix, globs)) {
      continue;
    }

    let resolvedPath: string;
    try {
      resolvedPath = await resolveWithinWorkspace(fullPath, root, "file");
    } catch (err) {
      if (err instanceof PathContainmentError) {
        skipped.push(relPosix);
        continue;
      }
      throw err;
    }

    const st = await stat(resolvedPath);
    if (!st.isFile()) {
      continue;
    }

    const rawText = await readFile(resolvedPath, "utf8");
    out.push({
      relPath: relPosix,
      resolvedPath,
      sourceId: `${sourcePrefix}${relPosix.normalize("NFC")}`,
      contentHash: contentHash(rawText),
      sizeBytes: st.size,
      mtimeMs: st.mtimeMs,
    });
  }
}

export async function syncFolder(
  folder: string,
  options: SyncFolderOptions = {},
): Promise<SyncResult> {
  const globs = options.globs ?? DEFAULT_GLOBS;
  const excludeGlobs = options.excludeGlobs ?? DEFAULT_EXCLUDES;
  const sourcePrefix = options.sourcePrefix ?? "file:";
  const dryRun = options.dryRun ?? false;
  const removeMissing = options.removeMissing ?? false;

  const targetDir = options.workspaceRoot
    ? await resolveWithinWorkspace(folder, options.workspaceRoot, "folder")
    : await realpath(folder);
  const effectiveRoot = options.workspaceRoot ? await realpath(options.workspaceRoot) : targetDir;

  let currentState: SyncState;
  let stateFile: string | undefined;
  if (options.state) {
    currentState = options.state;
    stateFile = options.statePath;
  } else if (options.statePath) {
    stateFile = options.workspaceRoot
      ? await resolveWithinWorkspace(options.statePath, effectiveRoot, "statePath")
      : options.statePath;
    currentState = await loadSyncState(stateFile, targetDir);
  } else {
    currentState = { workspace: targetDir, files: {} };
  }

  const scanned: ScannedFile[] = [];
  const skippedOutsideWorkspace: string[] = [];
  await walkFolder(
    targetDir,
    targetDir,
    globs,
    excludeGlobs,
    sourcePrefix,
    scanned,
    skippedOutsideWorkspace,
  );
  scanned.sort((a, b) => a.relPath.localeCompare(b.relPath));

  const nextFiles: Record<string, SyncFileEntry> = { ...currentState.files };
  const seen = new Set<string>();
  const added: string[] = [];
  const updated: string[] = [];
  const unchanged: string[] = [];
  const removed: string[] = [];
  const errors: Array<{ path: string; code: string; error: string }> = [];
  const actions: SyncAction[] = [];

  for (const file of scanned) {
    if (options.maxFileBytes !== undefined && file.sizeBytes > options.maxFileBytes) {
      errors.push({
        path: file.relPath,
        code: "file_too_large",
        error: `File exceeds maxFileBytes (${file.sizeBytes} > ${options.maxFileBytes}).`,
      });
      continue;
    }

    seen.add(file.relPath);
    const prev = currentState.files[file.relPath];
    if (prev && prev.contentHash === file.contentHash) {
      unchanged.push(file.relPath);
      actions.push({
        action: "unchanged",
        relPath: file.relPath,
        sourceId: file.sourceId,
        contentHash: file.contentHash,
        previousHash: prev.contentHash,
      });
      continue;
    }

    const kind = prev ? "updated" : "added";
    if (!dryRun && options.ingestFn) {
      const text = normalizeText(await readFile(file.resolvedPath, "utf8"));
      await options.ingestFn(text, {
        sourceId: file.sourceId,
        metadata: { path: file.relPath, contentHash: file.contentHash },
        replaceSource: true,
      });
    }

    if (kind === "added") {
      added.push(file.relPath);
    } else {
      updated.push(file.relPath);
    }
    actions.push({
      action: kind,
      relPath: file.relPath,
      sourceId: file.sourceId,
      contentHash: file.contentHash,
      ...(prev?.contentHash !== undefined ? { previousHash: prev.contentHash } : {}),
    });

    if (!dryRun) {
      nextFiles[file.relPath] = {
        relPath: file.relPath,
        sourceId: file.sourceId,
        contentHash: file.contentHash,
        sizeBytes: file.sizeBytes,
        mtimeMs: file.mtimeMs,
      };
    }
  }

  if (removeMissing) {
    const missing = Object.keys(currentState.files)
      .filter((k) => !seen.has(k))
      .sort();
    for (const relPath of missing) {
      const prev = currentState.files[relPath];
      if (!prev) continue;
      if (!dryRun && options.removeFn) {
        await options.removeFn(prev.sourceId, { mode: "retire" });
      }
      removed.push(relPath);
      actions.push({
        action: "removed",
        relPath,
        sourceId: prev.sourceId,
        previousHash: prev.contentHash,
      });
      if (!dryRun) {
        delete nextFiles[relPath];
      }
    }
  }

  const nextState: SyncState = { workspace: targetDir, files: nextFiles };
  if (!dryRun && stateFile) {
    await saveSyncState(stateFile, nextState);
  }

  return {
    workspace: targetDir,
    dryRun,
    added,
    updated,
    unchanged,
    removed,
    skippedOutsideWorkspace,
    errors,
    actions,
    state: dryRun ? currentState : nextState,
  };
}
