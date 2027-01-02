// The rules every page must keep, as checks of the page on screen (docs/testing.md#page-rules).
import type { Page } from '@playwright/test'

export type Rule = 'focus' | 'tab' | 'size'

export type Fault = {
  rule: Rule
  /** The control at fault, or for `focus` the press that lost it. Known failures are found by it. */
  control: string
  /** What helps to find it, and may change from run to run. */
  detail?: string
  /** For `size`, how many small controls have this name. */
  count?: number
}

/** Lower on purpose (docs/ui-patterns.md, Known gaps): what matches, and the height it keeps. */
const ON_PURPOSE: [selector: string, height: number][] = [
  // The icons in the bars over a Terminal.
  ['.view-bar button, .view-bar a', 40],
  // A Card's line of its Run.
  ['.run-card-line', 36],
]

const LEAST = 44

/** What the checks below need in the page. */
function inPage() {
  const words = (text: string) =>
    text
      .replace(/\s+/g, ' ')
      .trim()
      // Numbers, times and the throwaway directory differ between runs.
      .replace(/cdeck-preview\.\w+/g, 'cdeck-preview')
      .replace(/\d+/g, 'N')
      .slice(0, 60)

  const ROLES: Record<string, string> = { a: 'link', textarea: 'textbox', input: 'textbox', select: 'combobox' }

  /** A control as its message names it: what it is, and what it says. */
  function describe(element: Element): string {
    const tag = element.tagName.toLowerCase()
    const type = element.getAttribute('type')
    const role =
      element.getAttribute('role') ??
      (tag === 'input' && (type === 'checkbox' || type === 'radio') ? type : (ROLES[tag] ?? tag))
    const labelledBy = element.getAttribute('aria-labelledby')
    const field = element as HTMLInputElement
    const name =
      element.getAttribute('aria-label') ||
      (labelledBy && document.getElementById(labelledBy)?.textContent) ||
      field.labels?.[0]?.textContent ||
      field.placeholder ||
      // Of a block with controls in it, the words are too many and change.
      (['div', 'section', 'ul', 'ol', 'pre'].includes(tag) ? `.${element.classList[0] ?? ''}` : '') ||
      (element as HTMLElement).innerText ||
      element.getAttribute('title') ||
      `.${element.classList[0] ?? ''}`
    return `${role} "${words(name)}"`
  }

  const shown = (element: Element) =>
    element.checkVisibility({ visibilityProperty: true }) && !element.closest('[inert]')

  /** What lies over a control so that none of it is seen, or null. */
  function cover(element: Element): Element | null {
    const box = element.getBoundingClientRect()
    if (box.width <= 1 || box.height <= 1) return null
    const labels = [...((element as HTMLInputElement).labels ?? [])]
    let over: Element | null = null
    // The middle and near each corner, each kept in the window.
    for (const [x, y] of [[0.5, 0.5], [0.1, 0.2], [0.9, 0.2], [0.1, 0.8], [0.9, 0.8]]) {
      const left = box.left + box.width * x
      const top = box.top + box.height * y
      if (left < 0 || top < 0 || left >= window.innerWidth || top >= window.innerHeight) continue
      const hit = document.elementFromPoint(left, top)
      if (!hit || element.contains(hit) || hit.contains(element)) return null
      if (labels.some((label) => label.contains(hit))) return null
      // The terminal's own screen is drawn over the field that takes its typing.
      if (element.closest('.xterm')?.contains(hit)) return null
      over = hit
    }
    return over
  }

  /** The layer a cover belongs to. */
  function layer(element: Element): string {
    // A drawer or a dialog counts whole, whichever part of it the control is behind.
    const found =
      element.closest('dialog, [role=dialog], aside') ??
      element.closest('.popover') ??
      element.closest('nav, header, [class*=bar]')
    if (!found) return describe(element)
    const label = found.getAttribute('aria-label')
    const role = found.getAttribute('role') ?? found.tagName.toLowerCase()
    return label ? `${role} "${words(label)}"` : `${role} ".${found.classList[0] ?? ''}"`
  }

  return { describe, shown, cover, layer }
}

type Helpers = ReturnType<typeof inPage>
type Marked = Window & {
  __rules: Helpers
  __seen?: Set<Element>
  __last?: Element | null
  /** Whether the walk has been outside the scope. */
  __left?: boolean
}

async function withHelpers(page: Page) {
  // Built code has no names to add, so the helpers travel as their own text.
  await page.evaluate(`window.__rules ??= (${inPage})()`)
}

/** A surface that isn't on screen has no faults to find, so that is an error. */
async function mustMatch(page: Page, scope: string) {
  if ((await page.locator(scope).count()) === 0) throw new Error(`Nothing matches "${scope}".`)
}

/** A drawer with no control in it, disabled ones counted, has not been filled. */
async function mustHoldControls(page: Page, scope: string) {
  const selector = 'a[href], button, input, select, textarea, summary, [tabindex]'
  if ((await page.locator(scope).locator(selector).count()) === 0) {
    throw new Error(`No control in "${scope}".`)
  }
}

/** The buttons and links in `scope` that are too low to tap, and how many share each name. */
export async function smallControls(page: Page, scope = 'body'): Promise<Fault[]> {
  await mustMatch(page, scope)
  await withHelpers(page)
  const found = await page.evaluate(
    ({ scope, onPurpose, least }) => {
      const { describe, shown } = (window as unknown as Marked).__rules
      const selector = 'button, a[href], summary, [role=button], [role=tab], input[type=submit]'
      return [...document.querySelectorAll(scope)].flatMap((area) =>
        [...area.querySelectorAll<HTMLElement>(selector)].flatMap((element) => {
          if (!shown(element)) return []
          const { width, height } = element.getBoundingClientRect()
          if (width <= 1 || height <= 1) return []
          // A link within a sentence is as tall as its line.
          const inSentence =
            element.tagName === 'A' &&
            getComputedStyle(element).display === 'inline' &&
            [...element.parentElement!.childNodes].some(
              (node) => node.nodeType === Node.TEXT_NODE && node.textContent!.trim(),
            )
          if (inSentence) return []
          const wanted = onPurpose.find(([own]) => element.matches(own))?.[1] ?? least
          if (height > wanted - 0.5) return []
          return [{ control: describe(element), detail: `It is ${Math.round(height)}px tall` }]
        }),
      )
    },
    { scope, onPurpose: ON_PURPOSE, least: LEAST },
  )
  return once(
    found.map((f) => ({
      rule: 'size',
      ...f,
      count: found.filter((g) => g.control === f.control).length,
    })),
  )
}

/** How long the focus is waited for, and how long it must stay off the body to count as kept. */
const FOCUS = { within: 3000, steady: 400 }

/**
 * Whether the focus was dropped by `press`, once what it opens or closes is on the page. Focus is
 * handed over after a render, and after a layer's history entry is left, so it is waited for: it is
 * kept once it has stayed off the body for a while, and lost if it never does within the limit.
 */
export async function lostFocus(page: Page, press: string): Promise<Fault[]> {
  const kept = await page.evaluate(async ({ within, steady }) => {
    const end = performance.now() + within
    let since: number | null = null
    while (performance.now() < end) {
      const at = document.activeElement
      if (!at || at === document.body) since = null
      else if (performance.now() - (since ??= performance.now()) >= steady) return true
      await new Promise((resolve) => setTimeout(resolve, 50))
    }
    return false
  }, FOCUS)
  return kept ? [] : [{ rule: 'focus', control: press }]
}

export type Walk = {
  /** Opens the scope again for the walk back, where it closes as Tab leaves it. */
  reopen?: () => Promise<void>
  /** What takes Tab by design, as a Terminal that takes your typing does. */
  keepsTab?: string
  /** Whether `scope` covers the page so that Tab rightly stays inside. If not, Tab must get out. */
  modal?: boolean
}

/**
 * Goes all the way round the page with Tab, then with Shift+Tab. Every control in `scope` must be
 * reached, no control may keep the key, and none reached may be hidden behind a layer. A `scope`
 * that isn't modal must also let the key out.
 *
 * With `keepsTab`, only what comes before it must be reached, by Tab from the top of the page.
 */
export async function tabWalk(
  page: Page,
  scope = 'body',
  { keepsTab, modal = true, reopen }: Walk = {},
): Promise<Fault[]> {
  await mustMatch(page, scope)
  await mustHoldControls(page, scope)
  const forwards = await walk(page, scope, 'Tab', { keepsTab, modal })
  if (keepsTab) return forwards
  // A menu goes when Tab leaves it.
  if (reopen && (await page.locator(scope).count()) === 0) await reopen()
  return [...forwards, ...(await walk(page, scope, 'Shift+Tab', { modal }))]
}

async function walk(
  page: Page,
  scope: string,
  key: 'Tab' | 'Shift+Tab',
  { keepsTab, modal }: Walk,
): Promise<Fault[]> {
  await withHelpers(page)
  if (keepsTab) {
    // From the top of the page: what keeps Tab may have the focus as the page opens.
    await page.evaluate(() => {
      const start = document.createElement('span')
      start.tabIndex = -1
      document.body.prepend(start)
      start.focus()
      start.remove()
    })
  }
  // The controls Tab is to reach: shown, not behind anything, one of each group of radio buttons.
  const { count, all } = await page.evaluate((scope) => {
    const marked = window as unknown as Marked
    const { shown, cover } = marked.__rules
    marked.__seen = new Set()
    marked.__last = null
    marked.__left = false
    const selector = 'a[href], button, input, select, textarea, summary, [tabindex]'
    const expected = [...document.querySelectorAll(scope)].flatMap((area) =>
      [...area.querySelectorAll<HTMLInputElement>(selector)].filter((element) => {
        if (element.tabIndex < 0 || element.matches(':disabled') || !shown(element)) return false
        if (element.type === 'radio') {
          const group = [...document.getElementsByName(element.name)] as HTMLInputElement[]
          if (element !== (group.find((radio) => radio.checked) ?? group[0])) return false
        }
        element.scrollIntoView({ block: 'center', behavior: 'instant' })
        return !cover(element)
      }),
    )
    ;(window as unknown as { __expected: Element[] }).__expected = expected
    // A walk may pass the whole page before it gets to the scope.
    return { count: expected.length, all: document.querySelectorAll(selector).length }
  }, scope)

  const opened = scope !== 'body'
  const faults: Fault[] = []
  const behind = new Map<string, string>()
  const way = key === 'Tab' ? 'Tab' : 'Shift+Tab'
  for (let press = 0; press < all + 60; press++) {
    await page.keyboard.press(key)
    const at = await page.evaluate(async (scope) => {
      const marked = window as unknown as Marked
      const { describe, cover, layer } = marked.__rules
      const element = document.activeElement
      const last = marked.__last
      marked.__last = element
      // Past the last control: the next press starts again.
      if (!element || element === document.body) return { at: 'body' as const }
      if (element === last) return { at: 'stuck' as const, control: describe(element) }
      marked.__left ||= ![...document.querySelectorAll(scope)].some((area) => area.contains(element))
      if (marked.__seen!.has(element)) return { at: 'round' as const }
      marked.__seen!.add(element)
      // What the page moves to keep the control in view has moved after a frame.
      await new Promise((resolve) => requestAnimationFrame(() => setTimeout(resolve)))
      const over = cover(element)
      return { at: 'new' as const, control: describe(element), behind: over && layer(over) }
    }, scope)
    if (at.at === 'round') break
    // It closed as the focus left it: what comes after is the page's, which is checked by itself.
    if (opened && (await page.locator(scope).count()) === 0) break
    if (at.at === 'stuck') {
      if (keepsTab && (await page.evaluate((own) => document.activeElement!.matches(own), keepsTab))) {
        // What comes after it, Tab is not to reach.
        await page.evaluate(() => {
          const marked = window as unknown as Marked & { __expected: Element[] }
          marked.__expected = marked.__expected.filter(
            (element) =>
              element.compareDocumentPosition(document.activeElement!) &
              Node.DOCUMENT_POSITION_FOLLOWING,
          )
        })
        break
      }
      // A page with a single control keeps Tab on it.
      if (count > 1) {
        faults.push({ rule: 'tab', control: `${way} does not leave ${at.control}` })
      }
      return faults
    }
    if (at.at === 'new' && at.behind && !behind.has(at.behind)) behind.set(at.behind, at.control)
  }
  for (const [over, first] of behind) {
    faults.push({
      rule: 'tab',
      control: `${way} reaches controls behind ${over}`,
      detail: `The first was ${first}`,
    })
  }
  const missed = await page.evaluate(() => {
    const marked = window as unknown as Marked & { __expected: Element[] }
    const { describe, shown } = marked.__rules
    return marked.__expected
      .filter((element) => element.isConnected && shown(element) && !marked.__seen!.has(element))
      .map(describe)
  })
  faults.push(...missed.map((control) => ({ rule: 'tab' as const, control: `${way} never reaches ${control}` })))
  if (!modal) {
    const held = await page.evaluate((scope) => {
      const marked = window as unknown as Marked
      return marked.__left ? null : marked.__rules.layer(document.querySelector(scope)!)
    }, scope)
    if (held) faults.push({ rule: 'tab', control: `${way} does not move out of ${held}` })
  }
  return once(faults)
}

function once(faults: Fault[]): Fault[] {
  return faults.filter((f, i) => faults.findIndex((g) => g.control === f.control) === i)
}
