import type { Page } from '@playwright/test'
import { expect, test } from './fixtures.ts'

/** Opens a page of the header's menu, which is More in the wide layout and Menu on a phone. */
async function openFromMenu(page: Page, name: string) {
  await page.goto('/board')
  await page.getByRole('button', { name: /^(More|Menu)$/ }).click()
  await page.getByText(name, { exact: true }).click()
}

test('Edit project says what is unsaved, stays open once saved, and sends only the change', async ({
  page,
}) => {
  const sent: unknown[] = []
  page.on('request', (r) => r.method() === 'PATCH' && sent.push(r.postDataJSON()))
  await openFromMenu(page, 'Edit project')
  const bar = page.getByRole('group', { name: 'Save' })
  const save = bar.getByRole('button', { name: 'Save' })
  const name = page.getByLabel('Name', { exact: true }).first()

  await name.press('Enter')
  await expect(save).toHaveAttribute('aria-disabled', 'true')
  await name.fill('Renamed')
  await expect(bar.getByText('Unsaved changes')).toBeInViewport()
  await save.press('Enter')
  await expect(bar.getByRole('status')).toHaveText('Saved')
  await expect(save).toBeFocused()

  await page.getByLabel('GitHub repo').fill('not a repo')
  await save.click()
  await expect(bar.getByRole('alert')).toBeInViewport()
  await page.getByLabel('GitHub repo').fill('')
  await expect(bar.getByRole('alert')).toHaveCount(0)
  expect(sent).toEqual([{ name: 'Renamed' }, { github_repo: 'not a repo' }])

  // Nothing is unsaved, so leaving asks nothing; a question would be dismissed, and stay.
  await page.getByRole('button', { name: 'Back to board' }).click()
  await expect(bar).toHaveCount(0)
})

test('Settings says Saved beside the control changed last, and sends a number once', async ({
  page,
}) => {
  const sent: unknown[] = []
  page.on('request', (r) => r.url().endsWith('/local-cap') && sent.push(r.postDataJSON()))
  await openFromMenu(page, 'Settings')
  const marks = page.locator('.saved-mark:not([data-state=away])')
  const status = page.locator('p.sr-only[role=status]')

  const cap = page.getByLabel('Local Attempts at once')
  await cap.fill('')
  await cap.pressSequentially('12')
  await expect(marks).toHaveText(['Unsaved changes'])
  await cap.press('Enter')
  await cap.blur()
  await expect(status).toHaveText('Saved: Local Attempts at once')
  expect(sent).toEqual([{ cap: 12 }])

  await page.getByRole('switch', { name: 'Offer it in the bars', exact: true }).click()
  await expect(status).toHaveText('Saved: Offer it in the bars')
  await expect(marks).toHaveText(['Saved'])

  await page.getByRole('button', { name: 'Add a Backend' }).click()
  await page.locator('.inline-form').getByLabel('Name').fill('home')
  await expect(marks).toHaveCount(0)
  const asked = page.waitForEvent('dialog')
  const back = page.getByRole('button', { name: 'Back to board' }).click()
  await (await asked).dismiss()
  await back
  await expect(page.getByRole('heading', { name: 'Settings', exact: true })).toBeVisible()
})
