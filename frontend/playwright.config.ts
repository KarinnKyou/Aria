import path from "node:path";
import { fileURLToPath } from "node:url";

import { defineConfig } from "@playwright/test";

const here = path.dirname(fileURLToPath(import.meta.url));
const python = path.resolve(here, "..", ".venv", "Scripts", "python.exe");
const port = process.env.ARIA_E2E_PORT ?? "8431";
const baseURL = `http://127.0.0.1:${port}`;

export default defineConfig({
  testDir: "./e2e",
  fullyParallel: false,
  workers: 1,
  timeout: 30_000,
  expect: { timeout: 7_000 },
  reporter: [["list"]],
  use: {
    baseURL,
    viewport: { width: 1440, height: 900 },
    trace: "retain-on-failure",
    screenshot: "only-on-failure",
    launchOptions: {
      args: ["--enable-unsafe-swiftshader", "--use-angle=swiftshader"],
    },
  },
  webServer: {
    command: `"${python}" e2e/server.py`,
    cwd: here,
    url: `${baseURL}/health`,
    reuseExistingServer: false,
    timeout: 30_000,
    env: { ...process.env, ARIA_E2E_PORT: port, ARIA_CLOCK: "0" },
  },
});
