// The browser tests in browser/ (docs/testing.md#browser-tests).
import { defineConfig, devices } from '@playwright/test'

export default defineConfig({
  testDir: 'browser',
  fullyParallel: true,
  // Each test has a cdeck and a Chromium of its own, so this bounds the memory of a run.
  workers: 4,
  // Nothing retries a test by itself.
  retries: 0,
  forbidOnly: !!process.env.CI,
  reporter: 'list',
  use: {
    screenshot: 'only-on-failure',
    trace: 'retain-on-failure',
  },
  projects: [
    { name: 'phone', use: devices['Pixel 7'] },
    { name: 'desktop', use: devices['Desktop Chrome'] },
  ],
})
