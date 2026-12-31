import { defineConfig } from "@playwright/test";

export default defineConfig({
  testDir: "e2e",
  timeout: 30_000,
  use: { baseURL: "http://127.0.0.1:8799" },
  webServer: {
    // The demo uses its own temporary database and never touches the Keychain.
    command: "uv run billdiff --demo --no-browser --port 8799",
    cwd: "..",
    url: "http://127.0.0.1:8799",
    reuseExistingServer: false,
    // The default is SIGKILL, which would leave the temporary database behind.
    gracefulShutdown: { signal: "SIGTERM", timeout: 5000 },
  },
});
