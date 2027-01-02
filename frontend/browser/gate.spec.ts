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

test('accepting a Close suggestion asks about open Child Tasks before it closes the Task', async ({
  cdeck,
  page,
}) => {
  await page.goto(`/runs/${await cdeck.sh('suggestions; echo "$SUGGEST_PARENT"')}`)
  const gate = page.getByLabel('At a Gate', { exact: true })
  await expect(gate).toContainText(/Duplicate of T-\d+\?/)
  await expect(gate.getByRole('button', { name: /Show the Plan limits in the header/ })).toBeVisible()
  await expect(gate.getByRole('button', { name: 'Keep it', exact: true })).toBeVisible()
  await gate.getByRole('button', { name: 'Close as wontfix', exact: true }).click()

  const asked = page.getByRole('dialog', { name: 'Open Child Tasks' })
  await expect(asked).toContainText('Move the figures into a menu')
  await asked.getByRole('button', { name: 'Finish them as wontfix', exact: true }).click()

  await expect(gate).toBeHidden()
  await expect(page.locator('.run-page-title')).toBeFocused()
  await page.reload()
  await expect(page.getByText('Completed', { exact: true }).first()).toBeVisible()
})
