import { openBoard, showColumn, wholeCard } from './board.ts'
import { expect, test } from './fixtures.ts'

const title = 'Untriaged sample Task'

test('a Run you start moves from Step to Step on its page', async ({ page, cdeck, isMobile }) => {
  await openBoard(page, 'Sample')
  await showColumn(page, isMobile, 'Next')
  await wholeCard(page, title).getByRole('button', { name: 'Run another Workflow…' }).click()
  await page.getByRole('button', { name: 'twice', exact: true }).click()
  await page.getByRole('dialog').getByRole('button', { name: 'Dispatch' }).click()

  await expect(page).toHaveURL(/\/runs\/\d+$/)
  const run = page.url().split('/').pop()
  const gate = page.getByLabel('At a Gate', { exact: true })
  await expect(gate).toContainText('Begin the work?')
  // Gone if the page is loaded again.
  await page.evaluate(() => Object.assign(window, { loadedOnce: true }))

  // Answered elsewhere, as by another device: the page is left to find out by itself.
  await cdeck.sh(`api POST runs/${run}/answer '{"answer":"go"}'`)
  await expect(gate).toContainText('Is the work done?')
  await cdeck.sh(`api POST runs/${run}/answer '{"answer":"done"}'`)
  await expect(page.getByText('Completed', { exact: true }).first()).toBeVisible()
  await expect(gate).toBeHidden()
  expect(await page.evaluate(() => 'loadedOnce' in window)).toBe(true)
})
