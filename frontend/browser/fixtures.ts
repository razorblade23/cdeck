// What every browser test gets (docs/testing.md#browser-tests).
import { writeFile } from 'node:fs/promises'
import { test as base } from '@playwright/test'
import { type Cdeck, startCdeck } from './cdeck.ts'

export { expect } from '@playwright/test'

export const test = base.extend<{ cdeck: Cdeck }>({
  // A cdeck of its own for each test, so that no test sees what another one did.
  cdeck: [
    // Playwright reads what a fixture needs from this pattern, so it must stay though empty.
    // oxlint-disable-next-line no-empty-pattern
    async ({}, provide, testInfo) => {
      const cdeck = await startCdeck()
      try {
        await provide(cdeck)
        if (testInfo.status !== testInfo.expectedStatus) {
          // A file beside the screenshot and the trace, so that it stays after the run.
          const log = testInfo.outputPath('cdeck.log')
          await writeFile(log, await cdeck.log())
          await testInfo.attach('cdeck.log', { path: log, contentType: 'text/plain' })
        }
      } finally {
        await cdeck.stop()
      }
    },
    { timeout: 60_000 },
  ],
  // `page.goto('/board')` opens that page of the test's cdeck.
  baseURL: async ({ cdeck }, provide) => {
    await provide(cdeck.url)
  },
})
