import { defineConfig } from "@playwright/test";
import { tmpdir } from "node:os";
import { join } from "node:path";

const python = process.env.INTENTOS_PYTHON ?? "python";
const world = process.env.INTENTOS_E2E_DIR ?? join(tmpdir(), "intentos-e2e");
process.env.INTENTOS_E2E_DIR = world;

export default defineConfig({
  testDir: ".",
  outputDir: join(world, "results"),
  timeout: 45_000,
  workers: 1,
  use: { baseURL: "http://127.0.0.1:1420", channel: process.env.CI ? undefined : "chrome", viewport: { width: 1280, height: 860 }, trace: "retain-on-failure" },
  webServer: {
    command: `"${python}" -m tests.e2e.serve "${world}"`, cwd: join(import.meta.dirname, "../.."),
    url: "http://127.0.0.1:1420/api/v1/tools", reuseExistingServer: false, timeout: 60_000, gracefulShutdown: { signal: "SIGTERM", timeout: 5000 },
  },
});
