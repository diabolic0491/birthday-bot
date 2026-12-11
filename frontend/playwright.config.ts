import { defineConfig } from "@playwright/test";
export default defineConfig({
  testDir: "./tests/e2e",
  fullyParallel: false,
  workers: 1,
  timeout: 60000,
  snapshotPathTemplate: "{testDir}/visual/{arg}{ext}",
  expect: { toHaveScreenshot: { maxDiffPixelRatio: 0.01 } },
  reporter: [["list"], ["html", { open: "never" }]],
  use: {
    baseURL: "http://127.0.0.1:18792",
    viewport: { width: 390, height: 844 },
    trace: "retain-on-failure",
  },
  webServer: [
    {
      command:
        "MINIAPP_E2E=1 MINIAPP_TEST_PORT=18793 .venv/bin/python -m scripts.miniapp_test_server",
      cwd: "..",
      url: "http://127.0.0.1:18793/health/ready",
      timeout: 60000,
      reuseExistingServer: false,
    },
    {
      command:
        "npm run build && API_PROXY_TARGET=http://127.0.0.1:18793 npm exec vite preview -- --host 127.0.0.1 --port 18792",
      url: "http://127.0.0.1:18792",
      timeout: 120000,
      reuseExistingServer: false,
    },
  ],
});
