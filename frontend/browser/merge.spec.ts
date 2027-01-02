import { card, openBoard, showColumn } from './board.ts'
import { expect, test } from './fixtures.ts'

const title = 'Write down when to prune'

test('Merge brings the Task’s branch into main on GitHub and finishes the Task', async ({
  page,
  cdeck,
  isMobile,
}) => {
  // The press below waits for checks, which takes a minute (ADR-0086).
  test.setTimeout(120_000)
  await cdeck.sh('merge_sample')
  await openBoard(page, 'Orchard')
  await showColumn(page, isMobile, 'Next')
  await card(page, title).click()

  await page.getByRole('button', { name: 'Merge', exact: true }).click()
  const dialog = page.getByRole('dialog', { name: 'Merge' })
  await expect(dialog).toContainText('opens a Pull request ready for review and merges it')
  await dialog.getByRole('button', { name: 'Merge', exact: true }).click()

  // The Pull request the stand-in GitHub opened. It is merged only after the wait for checks.
  await expect(page.getByRole('link', { name: 'Pull request' }).first()).toHaveAttribute(
    'href',
    'https://github.com/sample/orchard/pull/1',
  )
  const task = await cdeck.sh('echo "$MERGE"')
  await expect
    .poll(async () => (await (await page.request.get(`/api/tasks/${task}`)).json()).column, {
      timeout: 90_000,
    })
    .toBe('done')
  // Read afresh, so that only what the backend holds can be on the page.
  await openBoard(page, 'Orchard')
  await showColumn(page, isMobile, 'Done')
  await expect(page.getByRole('region', { name: /^Done/ }).getByText(title)).toBeVisible()
  // `main` of the stand-in GitHub's repository has the branch's commit.
  expect(await cdeck.sh('git -C "$MERGE_ORIGIN" rev-parse main')).toBe(
    await cdeck.sh('echo "$MERGE_HEAD"'),
  )
})
