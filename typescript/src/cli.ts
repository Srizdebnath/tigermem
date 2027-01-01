#!/usr/bin/env node
/**
 * TigerMem CLI (TypeScript mirror of `src/tigermem/cli.py`).
 */

import * as fs from "node:fs";
import * as os from "node:os";
import * as path from "node:path";
import { pathToFileURL } from "node:url";
import { exportTypedSchema } from "./exportTgSchema.js";
import type { TBoxOntology } from "./exportTgSchema.js";
import { runStdioServer } from "./mcp.js";
import { GraphSettings, createStore, openClient, redactSecrets } from "./runtime.js";
import type { GraphSettingsOverrides } from "./runtime.js";

export const SUPPORTED_AGENTS = [
  "claude",
  "cursor",
  "codex",
  "vscode",
  "gemini",
  "windsurf",
] as const;
export type SupportedAgent = (typeof SUPPORTED_AGENTS)[number];

function agentConfigPath(agent: SupportedAgent): string {
  const home = os.homedir();
  switch (agent) {
    case "claude":
      return path.join(home, ".claude.json");
    case "cursor":
      return path.join(home, ".cursor", "mcp.json");
    case "codex":
      return path.join(home, ".codex", "config.json");
    case "vscode":
      return path.join(".vscode", "mcp.json");
    case "gemini":
      return path.join(home, ".gemini", "settings.json");
    case "windsurf":
      return path.join(home, ".codeium", "windsurf", "mcp_config.json");
  }
}

function buildAgentConfig(
  agent: SupportedAgent,
  settings: GraphSettings,
  includeWrite: boolean,
): Record<string, unknown> {
  const args = includeWrite ? ["mcp", "--tools", "write"] : ["mcp"];
  const env: Record<string, string> = {
    TIGERMEM_STORE: settings.store,
    TIGERMEM_NAMESPACE: settings.namespace,
  };
  if (settings.store === "tigergraph") {
    if (settings.tgHost) env.TIGERMEM_TG_HOST = settings.tgHost;
    if (settings.tgGraph) env.TIGERMEM_TG_GRAPH = settings.tgGraph;
  } else {
    env.TIGERMEM_SQLITE_PATH = settings.sqlitePath;
  }
  const entry = { command: "tigermem", args, env };
  if (agent === "vscode") {
    return { servers: { tigermem: { type: "stdio", ...entry } } };
  }
  return { mcpServers: { tigermem: entry } };
}

interface ParsedArgs {
  flags: Record<string, string | boolean>;
  positionals: string[];
}

function parseArgv(argv: string[]): ParsedArgs {
  const flags: Record<string, string | boolean> = {};
  const positionals: string[] = [];
  for (let i = 0; i < argv.length; i += 1) {
    const token = argv[i];
    if (token === undefined) continue;
    if (token.startsWith("--")) {
      const eq = token.indexOf("=");
      if (eq !== -1) {
        flags[token.slice(2, eq)] = token.slice(eq + 1);
      } else {
        const key = token.slice(2);
        const next = argv[i + 1];
        if (next !== undefined && !next.startsWith("--")) {
          flags[key] = next;
          i += 1;
        } else {
          flags[key] = true;
        }
      }
    } else {
      positionals.push(token);
    }
  }
  return { flags, positionals };
}

function flagString(flags: Record<string, string | boolean>, key: string): string | undefined {
  const val = flags[key];
  return typeof val === "string" ? val : undefined;
}

function settingsFromFlags(flags: Record<string, string | boolean>): GraphSettings {
  const overrides: GraphSettingsOverrides = {};
  const set = <K extends keyof GraphSettingsOverrides>(
    key: K,
    value: GraphSettingsOverrides[K] | undefined,
  ): void => {
    if (value !== undefined) {
      overrides[key] = value;
    }
  };
  set("store", flagString(flags, "store"));
  set("namespace", flagString(flags, "namespace"));
  set("level", flagString(flags, "level") as GraphSettingsOverrides["level"]);
  set("maxTier", flagString(flags, "max-tier") as GraphSettingsOverrides["maxTier"]);
  set("schemaMode", flagString(flags, "schema-mode") as GraphSettingsOverrides["schemaMode"]);
  set("tgHost", flagString(flags, "tg-host"));
  set("tgGraph", flagString(flags, "tg-graph"));
  set("tgToken", flagString(flags, "tg-token"));
  set("tgSecret", flagString(flags, "tg-secret"));
  const portRaw = flagString(flags, "tg-port");
  set("tgPort", portRaw !== undefined ? Number(portRaw) : undefined);
  set("sqlitePath", flagString(flags, "sqlite-path"));
  set("mcpTools", flagString(flags, "tools") as GraphSettingsOverrides["mcpTools"]);
  return GraphSettings.fromEnv(process.env, overrides);
}

function emit(data: unknown): void {
  process.stdout.write(`${JSON.stringify(data, null, 2)}\n`);
}

export async function main(argv: string[] = process.argv.slice(2)): Promise<number> {
  const { flags, positionals } = parseArgv(argv);
  const command = positionals[0];
  if (!command || flags.help) {
    const usage =
      "Usage: tigermem [--store sqlite|tigergraph] [--namespace ns] <doctor|init|install|export-typed-schema|mcp> [options]\n";
    if (!command && !flags.help) {
      process.stderr.write(usage);
      return 2;
    }
    process.stdout.write(usage);
    return 0;
  }

  let settings: GraphSettings;
  try {
    settings = settingsFromFlags(flags);
  } catch (err) {
    const msg = err instanceof Error ? err.message : String(err);
    process.stderr.write(`Configuration error: ${msg}\n`);
    return 2;
  }

  if (command === "init") {
    const envPath = flagString(flags, "path") ?? ".env";
    const content = [
      "# TigerMem environment configuration",
      `TIGERMEM_STORE=${settings.store}`,
      `TIGERMEM_NAMESPACE=${settings.namespace}`,
      `TIGERMEM_LEVEL=${settings.level}`,
      "TIGERMEM_TG_HOST=",
      "TIGERMEM_TG_GRAPH=",
      "TIGERMEM_TG_TOKEN=",
      "TIGERMEM_TG_SECRET=",
      "TIGERMEM_TG_PORT=443",
      `TIGERMEM_SQLITE_PATH=${settings.sqlitePath}`,
      "",
    ].join("\n");
    if (flags["dry-run"]) {
      emit({ path: envPath, dry_run: true, content });
      return 0;
    }
    if (fs.existsSync(envPath) && !flags.force) {
      process.stderr.write(
        `Refusing to overwrite existing ${envPath} (pass --force to overwrite)\n`,
      );
      return 1;
    }
    fs.mkdirSync(path.dirname(path.resolve(envPath)), { recursive: true });
    fs.writeFileSync(envPath, content, "utf8");
    emit({ path: envPath, created: true });
    return 0;
  }

  if (command === "install") {
    const agent = positionals[1] as SupportedAgent | undefined;
    if (!agent || !SUPPORTED_AGENTS.includes(agent)) {
      process.stderr.write(
        `Unsupported agent '${agent ?? ""}'; expected one of: ${SUPPORTED_AGENTS.join(", ")}\n`,
      );
      return 1;
    }
    const includeWrite = settings.mcpTools === "write" || settings.mcpTools === "all";
    const snippet = buildAgentConfig(agent, settings, includeWrite);
    const target = flagString(flags, "config-path") ?? agentConfigPath(agent);
    if (flags["dry-run"]) {
      emit({ agent, config_path: target, dry_run: true, config: snippet });
      return 0;
    }
    const rootKey = agent === "vscode" ? "servers" : "mcpServers";
    let existing: Record<string, unknown> = {};
    if (fs.existsSync(target)) {
      const raw = fs.readFileSync(target, "utf8").trim();
      if (raw) existing = JSON.parse(raw) as Record<string, unknown>;
    }
    const existingServers = (existing[rootKey] ?? {}) as Record<string, unknown>;
    existing[rootKey] = { ...existingServers, ...(snippet[rootKey] as Record<string, unknown>) };
    fs.mkdirSync(path.dirname(path.resolve(target)), { recursive: true });
    fs.writeFileSync(target, `${JSON.stringify(existing, null, 2)}\n`, "utf8");
    emit({ agent, config_path: target, installed: true });
    return 0;
  }

  if (command === "doctor") {
    const report: Record<string, unknown> = {
      ok: true,
      settings: settings.toSafeObject(),
      checks: {},
    };
    const checks = report.checks as Record<string, unknown>;
    try {
      settings.validateForStore();
      checks.config = { ok: true };
    } catch (err) {
      report.ok = false;
      const msg = err instanceof Error ? err.message : String(err);
      checks.config = { ok: false, error: redactSecrets(msg, settings) };
      emit(report);
      return 1;
    }
    try {
      const store = (await createStore(settings)) as {
        initialize?: () => Promise<void>;
        close?: () => Promise<void>;
      };
      checks.storeFactory = { ok: true };
      if (typeof store.initialize === "function") {
        await store.initialize();
        checks.initialize = { ok: true };
      }
      if (typeof store.close === "function") {
        await store.close();
      }
    } catch (err) {
      report.ok = false;
      const msg = err instanceof Error ? err.message : String(err);
      checks.store = { ok: false, error: redactSecrets(msg, settings) };
      emit(report);
      return 1;
    }
    emit(report);
    return 0;
  }

  if (command === "export-typed-schema") {
    try {
      const schemaFile = flagString(flags, "schema-file");
      const schemaJson = flagString(flags, "schema-json");
      let tbox: TBoxOntology | null = null;
      if (schemaFile) {
        tbox = JSON.parse(fs.readFileSync(schemaFile, "utf8")) as TBoxOntology;
      } else if (schemaJson) {
        tbox = JSON.parse(schemaJson) as TBoxOntology;
      } else {
        const client = await openClient(settings);
        try {
          if (typeof client.initialize === "function") await client.initialize();
          tbox = (await client.loadSchema()) as unknown as TBoxOntology | null;
        } finally {
          if (typeof client.close === "function") await client.close();
        }
        if (!tbox) {
          process.stderr.write(
            "No schema found in namespace; pass --schema-file or --schema-json.\n",
          );
          return 1;
        }
      }
      const graphName = flagString(flags, "graph-name") ?? "TigerMemTyped";
      const jobName = flagString(flags, "job-name") ?? "load_tigermem_projection";
      const vecDimRaw = flagString(flags, "vector-dim");
      const vectorDim = vecDimRaw !== undefined ? Number(vecDimRaw) : undefined;
      const exported = exportTypedSchema(tbox, {
        graphName,
        jobName,
        ...(vectorDim !== undefined ? { vectorDim } : {}),
        includeReverseEdges: !flags["no-reverse-edges"],
      });
      const outputDir = flagString(flags, "output-dir");
      if (outputDir) {
        fs.mkdirSync(outputDir, { recursive: true });
        const base = exported.graphName.toLowerCase();
        const schemaPath = path.join(outputDir, `${base}_schema.gsql`);
        const loadingPath = path.join(outputDir, `${base}_loading_job.gsql`);
        fs.writeFileSync(schemaPath, `${exported.schemaDdl}\n`, "utf8");
        fs.writeFileSync(loadingPath, `${exported.loadingJobDdl}\n`, "utf8");
        const written: Record<string, string> = { schema: schemaPath, loading_job: loadingPath };
        if (exported.vectorDdl) {
          const vecPath = path.join(outputDir, `${base}_vectors.gsql`);
          fs.writeFileSync(vecPath, `${exported.vectorDdl}\n`, "utf8");
          written.vectors = vecPath;
        }
        emit(written);
        return 0;
      }
      process.stdout.write(`${exported.combinedGsql}\n`);
      return 0;
    } catch (err) {
      const msg = err instanceof Error ? err.message : String(err);
      process.stderr.write(`Error: ${redactSecrets(msg, settings)}\n`);
      return 1;
    }
  }

  if (command === "mcp") {
    const includeWrite = settings.mcpTools === "write" || settings.mcpTools === "all";
    await runStdioServer({ settings, includeWrite });
    return 0;
  }

  process.stderr.write(`Unknown command: ${command}\n`);
  return 1;
}

function isMainModule(): boolean {
  const entry = process.argv[1];
  if (!entry) {
    return false;
  }
  try {
    return import.meta.url === pathToFileURL(fs.realpathSync(entry)).href;
  } catch {
    return false;
  }
}

if (isMainModule()) {
  main().then((code) => {
    process.exitCode = code;
  });
}
