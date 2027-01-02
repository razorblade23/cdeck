import { card, openBoard, showColumn, wholeCard } from './board.ts'
import { expect, test } from './fixtures.ts'

// An Issue of the sample's stand-in GitHub, which waits in Intake.
const title = 'The planting calendar skips February in a leap year'

test('Take on brings an Issue out of Intake and begins Triage', async ({ page, cdeck, isMobile }) => {
  await cdeck.sh('intake_samples')
  await openBoard(page, 'Garden')
  // A button at a desktop's width and a tab at a phone's.
  const intake = page.getByRole('button', { name: /^Intake\b/ })
  await intake.click()
  await card(page, title).click()
  await page.getByRole('button', { name: 'Take on', exact: true }).click()

  await expect(page.getByRole('button', { name: 'Take on', exact: true })).toBeHidden()
  // Read afresh, so that only what the backend holds can be on the page.
  await openBoard(page, 'Garden')
  await showColumn(page, isMobile, 'Later')
  await expect(card(page, title)).toBeVisible()
  // The Run of the Project's Triage Workflow waits at its Gate.
  await expect(wholeCard(page, title).getByRole('button', { name: 'At a Gate' })).toBeVisible()
})
