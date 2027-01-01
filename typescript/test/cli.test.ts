import assert from "node:assert/strict";
import { spawnSync } from "node:child_process";
import * as fs from "node:fs";
import * as os from "node:os";
import * as path from "node:path";
import { describe, it } from "node:test";

const cliPath = path.resolve(import.meta.dirname, "../src/cli.ts");
const packageDir = path.resolve(import.meta.dirname, "..");

describe("tigermem CLI", () => {
  it("prints usage when invoked through a symlink like npm's .bin shim", () => {
    const binDir = fs.mkdtempSync(path.join(os.tmpdir(), "tigermem-cli-"));
    try {
      const linkPath = path.join(binDir, "tigermem");
      fs.symlinkSync(cliPath, linkPath);
      const res = spawnSync(process.execPath, ["--import", "tsx", linkPath, "--help"], {
        cwd: packageDir,
        encoding: "utf8",
        timeout: 15000,
      });
      assert.equal(res.status, 0, res.stderr);
      assert.match(res.stdout, /Usage: tigermem/);
    } finally {
      fs.rmSync(binDir, { recursive: true, force: true });
    }
  });
});
