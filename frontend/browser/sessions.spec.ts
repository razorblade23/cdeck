import { expect, test } from './fixtures.ts'

test('the Sessions list opens a Terminal in one press, and each way of closing it leaves the focus in place', async ({
  page,
  cdeck,
}) => {
  await cdeck.sh('live_session')
  await page.goto('/board')
  const opener = page.getByRole('button', { name: 'Sessions', exact: true })
  const panel = page.getByRole('region', { name: 'Live Sessions' })
  const link = panel.getByRole('link', { name: 'Open terminal: Task with a live Session' })

  await opener.click()
  await expect(link).toBeVisible()
  await page.keyboard.press('Escape')
  await expect(panel).toBeHidden()
  await expect(opener).toBeFocused()

  await opener.click()
  await panel.getByRole('button', { name: 'Close' }).click()
  await expect(panel).toBeHidden()
  await expect(opener).toBeFocused()

  // A press elsewhere closes it and still does what it is for.
  await opener.click()
  await expect(link).toBeVisible()
  await page.getByRole('button', { name: /^Desk/ }).click()
  await expect(panel).toBeHidden()
  await expect(page.getByRole('heading', { name: 'Desk', level: 1 })).toBeVisible()
  await expect(page).toHaveURL(/\/$/)

  await opener.click()
  await link.click()
  await expect(page).toHaveURL(/\/terminal$/)
  const input = page.getByRole('textbox', { name: 'Terminal input' })
  await expect(page.locator('.xterm-rows')).toContainText('Stand-in Agent')

  // Escape typed in the Terminal is the Agent's. Closing the list gives the Terminal the keys.
  await opener.click()
  await input.focus()
  await page.keyboard.press('Escape')
  await expect(link).toBeVisible()
  await panel.getByRole('button', { name: 'Close' }).click()
  await expect(panel).toBeHidden()
  await expect(input).toBeFocused()

  await page.goBack()
  await expect(page).toHaveURL(/\/$/)
})

test('stopping a Session from the list keeps the focus in it', async ({ page, cdeck }) => {
  await cdeck.sh('live_session')
  await page.goto('/board')
  page.on('dialog', (dialog) => void dialog.accept())
  await page.getByRole('button', { name: 'Sessions', exact: true }).click()
  const panel = page.getByRole('region', { name: 'Live Sessions' })
  await panel.getByRole('button', { name: 'Stop' }).focus()
  await page.keyboard.press('Enter')
  await expect(panel).toContainText('No Sessions are running.')
  await expect(panel.getByRole('button', { name: 'Close' })).toBeFocused()
})
