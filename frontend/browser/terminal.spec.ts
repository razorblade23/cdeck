import { expect, test } from './fixtures.ts'

test('what you type in a Session’s Terminal reaches its Agent, whose reply shows', async ({
  page,
  cdeck,
}) => {
  await cdeck.sh('live_session')
  await page.goto(`/tasks/${await cdeck.sh('echo "$LIVE"')}/terminal`)
  // What xterm.js has on its screen, which it draws as text.
  const screen = page.locator('.xterm-rows')
  await expect(screen).toContainText('Stand-in Agent')

  await page.locator('.xterm-screen').click()
  await page.keyboard.type('count the beds')
  await page.keyboard.press('Enter')
  // The Terminal echoes nothing by itself: the stand-in prints what it was sent.
  await expect(screen).toContainText('count the beds')
  await expect(screen).toContainText('Working...')

  await cdeck.sh('reply "There are seven beds."')
  await expect(screen).toContainText('There are seven beds.')
})
