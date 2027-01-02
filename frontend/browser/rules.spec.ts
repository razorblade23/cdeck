// Each page rule is shown to fail on a page that breaks it (docs/testing.md#page-rules). These pages
// are written here, so no cdeck is started.
import { expect, test } from '@playwright/test'
import { againstKnown, type KnownFailure } from './knownFailures.ts'
import { lostFocus, smallControls, tabWalk, type Fault } from './rules.ts'

const controls = (faults: Fault[]) => faults.map((fault) => `${fault.rule}: ${fault.control}`)

test('a button or link under 44px is found, and one on purpose is not', async ({ page }) => {
  await page.setContent(`
    <style>button, a { display: inline-block; height: 44px } .low { height: 27px }</style>
    <button>Fine</button>
    <button class="low">Archive 12 things</button>
    <a class="low" href="/x">Pull request</a>
    <p>Read <a href="/y" style="display: inline">the docs</a> first.</p>
    <button class="run-card-line" style="height: 36px">Run line</button>
    <button class="low" style="display: none">Not shown</button>`)
  expect(controls(await smallControls(page))).toEqual([
    'size: button "Archive N things"',
    'size: link "Pull request"',
  ])
})

test('focus on the body after a press is found, naming the press', async ({ page }) => {
  await page.setContent(`<button onclick="this.remove()">Close</button><button>Other</button>`)
  await page.getByRole('button', { name: 'Close' }).press('Enter')
  expect(controls(await lostFocus(page, 'closing by Close'))).toEqual(['focus: closing by Close'])

  await page.getByRole('button', { name: 'Other' }).focus()
  expect(await lostFocus(page, 'closing by Close')).toEqual([])
})

test('a control that keeps Tab to itself is found, both ways', async ({ page }) => {
  await page.setContent(`
    <button>First</button>
    <textarea aria-label="Sticky" onkeydown="if (event.key === 'Tab') event.preventDefault()"></textarea>
    <button>Last</button>`)
  expect(controls(await tabWalk(page))).toEqual([
    'tab: Tab does not leave textbox "Sticky"',
    'tab: Shift+Tab does not leave textbox "Sticky"',
  ])
})

test('a control that keeps Tab by design is not a fault, and what comes before it is reached', async ({
  page,
}) => {
  await page.setContent(`
    <button>Bar</button>
    <textarea class="taker" aria-label="Terminal" autofocus
      onkeydown="if (event.key === 'Tab') event.preventDefault()"></textarea>`)
  expect(await tabWalk(page, 'body', '.taker')).toEqual([])

  await page.setContent(`
    <button tabindex="-1" id="skipped">Skipped</button>
    <button onkeydown="if (event.key === 'Tab') { event.preventDefault(); taker.focus() }">First</button>
    <button>Never</button>
    <textarea id="taker" class="taker" onkeydown="if (event.key === 'Tab') event.preventDefault()"></textarea>`)
  expect(controls(await tabWalk(page, 'body', '.taker'))).toEqual(['tab: Tab never reaches button "Never"'])
})

test('an area Tab never gets into is found', async ({ page }) => {
  // Tab goes round the two first buttons and never reaches the third.
  await page.setContent(`
    <button id="a">A</button>
    <button id="b" onkeydown="if (event.key === 'Tab' && !event.shiftKey) { event.preventDefault(); a.focus() }">B</button>
    <button>C</button>`)
  expect(controls(await tabWalk(page))).toContain('tab: Tab never reaches button "C"')
})

test('Tab reaching a control behind a layer is found, once for the layer', async ({ page }) => {
  await page.setContent(`
    <button style="position: absolute; top: 10px">Under one</button>
    <button style="position: absolute; top: 60px">Under two</button>
    <div role="dialog" aria-label="Panel" style="position: fixed; inset: 0; background: white">
      <button autofocus>Inside</button>
    </div>`)
  expect(controls(await tabWalk(page, '[role=dialog]'))).toEqual([
    'tab: Tab reaches controls behind dialog "Panel"',
    'tab: Shift+Tab reaches controls behind dialog "Panel"',
  ])
})

test('a page that keeps the rules has no faults', async ({ page }) => {
  await page.setContent(`
    <style>button, a, select { height: 44px; display: inline-block }</style>
    <nav><a href="/x">Home</a></nav>
    <main><button>One</button><details><summary style="height: 44px">More</summary><button>Folded</button></details>
    <label><input type="radio" name="r" checked> yes</label><label><input type="radio" name="r"> no</label></main>`)
  expect(await tabWalk(page)).toEqual([])
  expect(await smallControls(page)).toEqual([])
})

test('only a new fault fails, and so does a known failure that passes', async () => {
  const known: KnownFailure[] = [
    { task: 'T-1', page: 'Board', rule: 'tab', controls: ['button "Labels"'] },
    { task: 'T-2', page: 'Board', rule: 'tab', controls: ['button "Gone"'], width: 'phone' },
    // Of another page and of the other width: neither is expected here.
    { task: 'T-3', page: 'Desk', rule: 'tab', controls: ['button "Labels"'] },
    { task: 'T-4', page: 'Board', rule: 'tab', controls: ['button "Wide"'], width: 'desktop' },
  ]
  const fault = (control: string): Fault => ({ rule: 'tab', control })
  expect(
    againstKnown({ Board: [fault('button "Labels"'), fault('button "New"')] }, 'phone', known),
  ).toEqual([
    'New fault: page "Board", rule tab, control: button "New" (phone)',
    'Passes now: page "Board", rule tab, control: button "Gone" (phone). Take it off the known failures (T-2).',
  ])
})

test('a known failure of size is expected at the phone width alone', async () => {
  const known: KnownFailure[] = [
    { task: 'T-1', page: 'Board', rule: 'size', controls: ['button "Labels"'] },
  ]
  expect(againstKnown({ Board: [] }, 'desktop', known)).toEqual([])
  expect(againstKnown({ Board: [] }, 'phone', known)).toHaveLength(1)
})
