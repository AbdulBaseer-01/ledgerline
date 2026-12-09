// End-to-end suite for Ledgerline, driven by the globally installed `playwright-cli`.
//
//   node tests/e2e/run.mjs            # all specs except retraining
//   node tests/e2e/run.mjs --retrain  # also retrains the model through the UI (about a minute)
//
// Needs the API on E2E_API_URL (default http://localhost:8000/api) and the web app on
// E2E_BASE_URL (default http://localhost:3000), seeded with `python -m app.seed`.
// Each spec is a Playwright `async page => {}` function that throws when an expectation fails.
import { spawnSync } from "node:child_process";
import { mkdtempSync, readdirSync, readFileSync, rmSync, writeFileSync } from "node:fs";
import { tmpdir } from "node:os";
import { dirname, join } from "node:path";
import { fileURLToPath } from "node:url";

const here = dirname(fileURLToPath(import.meta.url));
const BASE = process.env.E2E_BASE_URL ?? "http://localhost:3000";
const API = process.env.E2E_API_URL ?? "http://localhost:8000/api";
const SESSION = "ledgerline-e2e";
const withRetrain = process.argv.includes("--retrain");
const work = mkdtempSync(join(tmpdir(), "ledgerline-e2e-"));

const cli = (...args) => {
  const r = spawnSync("playwright-cli", [`-s=${SESSION}`, ...args], { encoding: "utf8", shell: process.platform === "win32", cwd: work });
  return `${r.stdout ?? ""}${r.stderr ?? ""}`;
};

const specs = readdirSync(join(here, "specs"))
  .filter((f) => f.endsWith(".js"))
  .filter((f) => withRetrain || !f.includes("retrain"))
  .sort();

cli("open", `${BASE}/login`);
cli("resize", "1440", "900");
let failed = 0;
try {
  for (const spec of specs) {
    const src = readFileSync(join(here, "specs", spec), "utf8").replaceAll("__BASE__", BASE).replaceAll("__API__", API);
    const file = join(work, spec);
    writeFileSync(file, src);
    const t0 = Date.now();
    const out = cli("run-code", `--filename=${file}`);
    const secs = ((Date.now() - t0) / 1000).toFixed(1);
    if (out.includes("### Error") || !out.includes("### Result")) {
      failed++;
      console.log(`✖ ${spec} (${secs}s)\n${out.split("### Ran Playwright code")[0].trim()}\n`);
    } else {
      const result = out.split("### Result")[1].split("###")[0].trim();
      console.log(`✔ ${spec} (${secs}s) ${result.length > 300 ? `${result.slice(0, 300)}…` : result}`);
    }
  }
} finally {
  cli("close");
  rmSync(work, { recursive: true, force: true });
}
console.log(`\n${specs.length - failed} passed, ${failed} failed`);
process.exit(failed ? 1 : 0);
