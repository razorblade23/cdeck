import { expect, test } from './fixtures.ts'

test('a Gate you answer lets its Run go on', async ({ page }) => {
  // Run 1 of the sample data is At the Gate of a Workflow that has nothing after it.
  await page.goto('/runs/1')
  const gate = page.getByLabel('At a Gate', { exact: true })
  await expect(gate).toContainText('The brief is ready. Build it?')
  await gate.getByRole('button', { name: 'go', exact: true }).click()

  await expect(gate).toBeHidden()
  // Read afresh, so that only what the backend holds can be on the page.
  await page.reload()
  await expect(page.getByText('Completed', { exact: true }).first()).toBeVisible()
  await expect(gate).toBeHidden()
})
