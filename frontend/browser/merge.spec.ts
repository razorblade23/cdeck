import { card, openBoard, showColumn } from './board.ts'
import { expect, test } from './fixtures.ts'

const title = 'Write down when to prune'

test('Merge brings the Task’s branch into main on GitHub and finishes the Task', async ({
  page,
  cdeck,
  isMobile,
}) => {
  await cdeck.sh('merge_sample')
  await openBoard(page, 'Orchard')
  await showColumn(page, isMobile, 'Next')
  await card(page, title).click()

  await page.getByRole('button', { name: 'Merge', exact: true }).click()
  const dialog = page.getByRole('dialog', { name: 'Merge' })
  await expect(dialog).toContainText('opens a Pull request ready for review and merges it')
  await dialog.getByRole('button', { name: 'Merge', exact: true }).click()

  // The Pull request the stand-in GitHub opened and merged.
  await expect(page.getByRole('link', { name: 'Pull request' }).first()).toHaveAttribute(
    'href',
    'https://github.com/sample/orchard/pull/1',
  )
  // Read afresh, so that only what the backend holds can be on the page.
  await openBoard(page, 'Orchard')
  await showColumn(page, isMobile, 'Done')
  await expect(page.getByRole('region', { name: /^Done/ }).getByText(title)).toBeVisible()
  // `main` of the stand-in GitHub's repository has the branch's commit.
  expect(await cdeck.sh('git -C "$MERGE_ORIGIN" rev-parse main')).toBe(
    await cdeck.sh('echo "$MERGE_HEAD"'),
  )
})
