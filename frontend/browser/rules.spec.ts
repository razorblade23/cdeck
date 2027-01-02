// Each page rule is shown to fail on a page that breaks it (docs/testing.md#page-rules). These pages
// are written here, so no cdeck is started.
import { expect, test } from '@playwright/test'
import { againstKnown, unmatched, type KnownFailure } from './knownFailures.ts'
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

test('focus that comes back late is not lost', async ({ page }) => {
  await page.setContent(`<button onclick="this.blur(); setTimeout(() => other.focus(), 1000)">Close</button>
    <button id="other">Other</button>`)
  await page.getByRole('button', { name: 'Close' }).press('Enter')
  expect(await lostFocus(page, 'closing by Close')).toEqual([])
})

test('focus dropped a moment after the press is found', async ({ page }) => {
  await page.setContent(`<button onclick="setTimeout(() => this.remove(), 200)">Close</button>`)
  await page.getByRole('button', { name: 'Close' }).press('Enter')
  expect(controls(await lostFocus(page, 'closing by Close'))).toEqual(['focus: closing by Close'])
})

test('small controls of one name are counted', async ({ page }) => {
  await page.setContent(`<button style="height: 20px">T-1</button><button style="height: 20px">T-2</button>`)
  expect(await smallControls(page)).toMatchObject([{ control: 'button "T-N"', count: 2 }])
})

test('a scope that matches nothing, or holds no control, is not a page without faults', async ({
  page,
}) => {
  await page.setContent(`<div class="empty">Words</div><button>Outside</button>`)
  await expect(tabWalk(page, '.gone')).rejects.toThrow('Nothing matches ".gone"')
  await expect(smallControls(page, '.gone')).rejects.toThrow('Nothing matches ".gone"')
  await expect(tabWalk(page, '.empty')).rejects.toThrow('No control in ".empty"')
})

// Tab and Shift+Tab go round the two buttons of the panel.
const TRAP = `
  <button>Before</button>
  <aside aria-label="Side" onkeydown="if (event.key === 'Tab') {
      event.preventDefault();
      (document.activeElement === one ? two : one).focus() }">
    <button id="one" autofocus>One</button><button id="two">Two</button>
  </aside>
  <button>After</button>`

test('a panel that is not modal and holds on to Tab is found, and a modal one is not', async ({
  page,
}) => {
  await page.setContent(TRAP)
  expect(controls(await tabWalk(page, 'aside', { modal: false }))).toEqual([
    'tab: Tab does not move out of aside "Side"',
    'tab: Shift+Tab does not move out of aside "Side"',
  ])
  await page.setContent(TRAP)
  expect(await tabWalk(page, 'aside', { modal: true })).toEqual([])

  await page.setContent(`<button>Before</button><aside><button autofocus>One</button></aside>`)
  expect(await tabWalk(page, 'aside', { modal: false })).toEqual([])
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
  expect(await tabWalk(page, 'body', { keepsTab: '.taker' })).toEqual([])

  await page.setContent(`
    <button tabindex="-1" id="skipped">Skipped</button>
    <button onkeydown="if (event.key === 'Tab') { event.preventDefault(); taker.focus() }">First</button>
    <button>Never</button>
    <textarea id="taker" class="taker" onkeydown="if (event.key === 'Tab') event.preventDefault()"></textarea>`)
  expect(controls(await tabWalk(page, 'body', { keepsTab: '.taker' }))).toEqual(['tab: Tab never reaches button "Never"'])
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
    { task: 'T-1', page: 'Board', rule: 'size', controls: { 'button "Labels"': 1 } },
  ]
  expect(againstKnown({ Board: [] }, 'desktop', known)).toEqual([])
  expect(againstKnown({ Board: [] }, 'phone', known)).toHaveLength(1)
})

test('one more or one fewer small control than is listed fails', async () => {
  const known: KnownFailure[] = [
    { task: 'T-1', page: 'Board', rule: 'size', controls: { 'button "T-N"': 2 } },
  ]
  const found = (count: number) => ({
    Board: [{ rule: 'size' as const, control: 'button "T-N"', count }],
  })
  expect(againstKnown(found(2), 'phone', known)).toEqual([])
  expect(againstKnown(found(3), 'phone', known)).toEqual([
    'New fault: page "Board", rule size, control: button "T-N" (phone): 3 of them, 2 listed (T-1)',
  ])
  expect(againstKnown(found(1), 'phone', known)).toEqual([
    'Passes now: page "Board", rule size, control: button "T-N" (phone): 1 of them, 2 listed. Correct the known failures (T-1).',
  ])
})

test('a known failure of a page that is not checked fails', async () => {
  const groups = [{ surfaces: [{ name: 'Board' }, { name: 'Menu', width: 'phone' as const }] }]
  const entry = (page: string, more: object = {}) =>
    ({ task: 'T-1', page, rule: 'tab', controls: ['x'], ...more }) as KnownFailure
  expect(unmatched([entry('Board'), entry('Menu', { width: 'phone' })], groups)).toEqual([])
  expect(
    unmatched([entry('Bord'), entry('Menu', { width: 'desktop' }), entry('Menu', { rule: 'size', width: 'desktop', controls: {} })], groups),
  ).toEqual([
    'No page "Bord" is checked: correct the known failure of T-1.',
    'No page "Menu" is checked at the desktop width: correct the known failure of T-1.',
    'A known failure of size is checked at the phone width alone: correct page "Menu" (T-1).',
  ])
})
