import { defineConfig, devices } from "@playwright/test";

const baseURL = process.env.PLAYWRIGHT_BASE_URL ?? "http://127.0.0.1:3100";
const shellV2URL = process.env.PLAYWRIGHT_SHELL_V2_BASE_URL ?? "http://127.0.0.1:3101";

export default defineConfig({
  testDir: "./tests/e2e",
  outputDir: "output/playwright/test-results",
  fullyParallel: true,
  forbidOnly: Boolean(process.env.CI),
  retries: process.env.CI ? 2 : 0,
  timeout: 30_000,
  expect: {
    timeout: 7_500
  },
  reporter: process.env.CI
    ? [["github"], ["html", { open: "never", outputFolder: "output/playwright/report" }]]
    : "list",
  use: {
    trace: "retain-on-failure",
    screenshot: "only-on-failure"
  },
  projects: [
    {
      name: "chromium",
      testIgnore: /shell-v2\.spec\.ts/,
      use: { ...devices["Desktop Chrome"], baseURL }
    },
    {
      name: "chromium-shell-v2",
      testMatch: /shell-v2\.spec\.ts/,
      use: { ...devices["Desktop Chrome"], baseURL: shellV2URL }
    }
  ],
  webServer: process.env.PLAYWRIGHT_BASE_URL
    ? undefined
    : [
        {
          command: "npm run dev -- --hostname 127.0.0.1 --port 3100",
          url: baseURL,
          reuseExistingServer: false,
          timeout: 120_000,
          env: {
            ...process.env,
            NEXT_PUBLIC_UI_SHELL_V2: "false",
            NEXT_DIST_DIR: ".next-e2e-v1"
          }
        },
        {
          command: "npm run dev -- --hostname 127.0.0.1 --port 3101",
          url: shellV2URL,
          reuseExistingServer: false,
          timeout: 120_000,
          env: {
            ...process.env,
            NEXT_PUBLIC_UI_SHELL_V2: "true",
            NEXT_DIST_DIR: ".next-e2e-v2"
          }
        }
      ]
});
