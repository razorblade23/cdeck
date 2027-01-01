import assert from 'node:assert/strict'
import { readFileSync } from 'node:fs'
import { test, type TestContext } from 'node:test'
import { fileURLToPath } from 'node:url'
import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { act, createElement, type ComponentType } from 'react'
import { runnerImport } from 'vite'
import { aRun } from './fixtures/run.ts'

// How tall Merge is on the Run page, which React renders on a stand-in for the browser (as in
// tasks/mergeDrawer.test.ts). Nothing is laid out there, so what is measured is the min-height and
// font-size that index.css, or the button's own style, gives it where it stands on the page.

const PHONE = 390
const WIDE = 1400
const REM = 16
const TAP_HEIGHT = 44

class Node {
  nodeName: string
  nodeType: number
  nodeValue: string | null
  parentNode: Node | null = null
  childNodes: Node[] = []
  attributes: Record<string, string> = {}
  namespaceURI = 'http://www.w3.org/1999/xhtml'
  style: Record<string, unknown> = { setProperty() {} }
  value = ''
  constructor(name: string, type = 1, text: string | null = null) {
    this.nodeName = name.toUpperCase()
    this.nodeType = type
    this.nodeValue = text
  }
  get options() {
    return this.childNodes
  }
  get tagName() {
    return this.nodeName
  }
  get ownerDocument() {
    return page
  }
  get firstChild() {
    return this.childNodes[0] ?? null
  }
  get textContent(): string {
    return this.nodeValue ?? this.childNodes.map((child) => child.textContent).join('')
  }
  set textContent(text: string) {
    this.childNodes = text === '' ? [] : [new Node('#text', 3, text)]
  }
  addEventListener() {}
  removeEventListener() {}
  setAttribute(name: string, value: string) {
    this.attributes[name] = String(value)
  }
  removeAttribute(name: string) {
    delete this.attributes[name]
  }
  appendChild(child: Node) {
    return this.insertBefore(child, null)
  }
  insertBefore(child: Node, before: Node | null) {
    child.parentNode?.removeChild(child)
    const at = before ? this.childNodes.indexOf(before) : this.childNodes.length
    this.childNodes.splice(at, 0, child)
    child.parentNode = this
    return child
  }
  removeChild(child: Node) {
    this.childNodes.splice(this.childNodes.indexOf(child), 1)
    child.parentNode = null
    return child
  }
  contains(node: Node | null) {
    for (let at = node; at; at = at.parentNode) if (at === this) return true
    return false
  }
  find(wanted: (node: Node) => boolean): Node | undefined {
    if (wanted(this)) return this
    for (const child of this.childNodes) {
      const found = child.find(wanted)
      if (found) return found
    }
  }
  findAll(wanted: (node: Node) => boolean): Node[] {
    const below = this.childNodes.flatMap((child) => child.findAll(wanted))
    return wanted(this) ? [this, ...below] : below
  }
}

class Page extends Node {
  documentElement = new Node('html')
  body = this.documentElement.appendChild(new Node('body'))
  activeElement = this.body
  get defaultView() {
    return globalThis
  }
  createElement(name: string) {
    return new Node(name)
  }
  createElementNS(_namespace: string, name: string) {
    return new Node(name)
  }
  createTextNode(text: string) {
    return new Node('#text', 3, text)
  }
}

const page: Page = new Page('#document', 9)

/** How wide the window is. */
let width = PHONE

/** Whether a media query holds in a window of this width that is touched, not pointed at. */
function holds(query: string): boolean {
  return query.split(/\s+and\s+/).every((part) => {
    const limit = /^\((max|min)-width:\s*(\d+)px\)$/.exec(part.trim())
    if (!limit) return /^\((pointer: coarse|hover: none)\)$/.test(part.trim())
    return limit[1] === 'max' ? width <= Number(limit[2]) : width >= Number(limit[2])
  })
}

class FakeStream {
  static CLOSED = 2
  readyState = 1
  close() {}
}
class FakeObserver {
  observe() {}
  disconnect() {}
}
Object.assign(globalThis, {
  window: Object.assign(globalThis, { HTMLIFrameElement: class {} }),
  document: page,
  IS_REACT_ACT_ENVIRONMENT: true,
  innerWidth: width,
  history: { state: null, pushState() {}, replaceState() {}, back() {}, go() {} },
  location: { pathname: '/runs/1', search: '', hash: '' },
  addEventListener() {},
  removeEventListener() {},
  matchMedia: (query: string) => ({
    get matches() {
      return holds(query)
    },
    addEventListener() {},
    removeEventListener() {},
  }),
  EventSource: FakeStream,
  ResizeObserver: FakeObserver,
  HTMLElement: Node,
})

const { RunPageHost } = (
  await runnerImport<{ RunPageHost: ComponentType }>(
    fileURLToPath(new URL('./RunPage.tsx', import.meta.url)),
    { configFile: false, logLevel: 'error' },
  )
).module
// Only now, as it looks for a window when it loads.
const { createRoot } = await import('react-dom/client')

type Rule = { selector: string; body: string }

/** The rules that hold at the window's width, those in an at-rule that does included, in order. */
function rulesOf(css: string): Rule[] {
  const rules: Rule[] = []
  for (let at = 0; ; ) {
    const open = css.indexOf('{', at)
    if (open < 0) return rules
    let end = open + 1
    for (let depth = 1; depth > 0; end++) {
      if (css[end] === '{') depth++
      if (css[end] === '}') depth--
    }
    const selector = css.slice(at, open).split(';').at(-1)!.trim()
    const body = css.slice(open + 1, end - 1)
    if (!selector.startsWith('@')) rules.push({ selector, body })
    else if (selector.startsWith('@media') && holds(selector.slice(6).trim())) {
      rules.push(...rulesOf(body))
    }
    at = end
  }
}

const css = readFileSync(new URL('../index.css', import.meta.url), 'utf8').replace(
  /\/\*[\s\S]*?\*\//g,
  '',
)

/** Splits at the characters that `at` matches, outside brackets, and keeps them. */
function split(text: string, at: RegExp): string[] {
  const found = ['']
  let depth = 0
  for (const c of text) {
    if (c === ')' || c === ']') depth--
    if (depth === 0 && at.test(c)) found.push(c, '')
    else found[found.length - 1] += c
    if (c === '(' || c === '[') depth++
  }
  return found.map((part) => part.trim())
}

const alternatives = (list: string) => split(list, /,/).filter((part) => part !== ',')

const SIMPLE =
  /^(?:(\*|[a-z][\w-]*)|\.([\w-]+)|\[([\w-]+)(?:=['"]?([^'"\]]*)['"]?)?\]|:([\w-]+)(\()?)/

/** How specific a selector without combinators is for the element (classes × 1000 + tags), or null. */
function simple(selector: string, node: Node): number | null {
  let total = 0
  for (let rest = selector; rest; ) {
    const part = SIMPLE.exec(rest)
    if (!part) return null
    const [text, tag, className, attribute, value, pseudo, opens] = part
    rest = rest.slice(text.length)
    if (tag) {
      if (tag !== '*' && tag.toUpperCase() !== node.nodeName) return null
      if (tag !== '*') total += 1
    } else if (className) {
      if (!(node.attributes.class ?? '').split(/\s+/).includes(className)) return null
      total += 1000
    } else if (attribute) {
      const has = node.attributes[attribute]
      if (has === undefined || (value !== undefined && has !== value)) return null
      total += 1000
    } else if (opens) {
      let end = 0
      for (let depth = 1; depth > 0; end++) {
        if (rest[end] === '(') depth++
        if (rest[end] === ')') depth--
      }
      const inner = rest.slice(0, end - 1)
      rest = rest.slice(end)
      if (!['where', 'is', 'not'].includes(pseudo)) return null
      const matched = alternatives(inner)
        .map((one) => specificity(one, node))
        .filter((s) => s !== null)
      if ((pseudo === 'not') === matched.length > 0) return null
      if (pseudo === 'is') total += Math.max(...matched)
      if (pseudo === 'not') total += 1000
    } else {
      // A state, as hovered or focused, which the button is not in.
      return null
    }
  }
  return total
}

/** How specific the selector is for the element where it stands, or null if it isn't for it. */
function specificity(selector: string, node: Node): number | null {
  const parts = split(selector.replace(/\s*([>+~])\s*/g, '$1').replace(/\s+/g, ' '), /[\s>+~]/)
  const own = simple(parts.at(-1)!, node)
  if (own === null || parts.length === 1) return own
  const combinator = parts.at(-2)!
  const before = parts.slice(0, -2).map((part) => part || ' ').join('')
  const siblings = (node.parentNode?.childNodes ?? []).filter((n) => n.nodeType === 1)
  const earlier = siblings.slice(0, siblings.indexOf(node)).toReversed()
  const ancestors: Node[] = []
  for (let at = node.parentNode; at; at = at.parentNode) ancestors.push(at)
  const candidates =
    combinator === '>'
      ? ancestors.slice(0, 1)
      : combinator === '+'
        ? earlier.slice(0, 1)
        : combinator === '~'
          ? earlier
          : ancestors
  for (const candidate of candidates) {
    const rest = specificity(before, candidate)
    if (rest !== null) return own + rest
  }
  return null
}

/** What the element has of a property: its own style's, or else that of the rule that wins. */
function given(node: Node, property: 'min-height' | 'font-size'): string | undefined {
  let best = -1
  let value: string | undefined
  for (const { selector, body } of rulesOf(css)) {
    const declared = new RegExp(`(?:^|[;\\s])${property}:\\s*([^;]+)`).exec(body)?.[1]
    if (!declared) continue
    for (const one of alternatives(selector)) {
      const s = specificity(one, node)
      if (s === null || s < best) continue
      best = s
      value = declared.trim()
    }
  }
  const own = node.style[property === 'min-height' ? 'minHeight' : 'fontSize']
  return own ? String(own) : value
}

/** The element's min-height in px. */
function minHeight(node: Node): number {
  const value = given(node, 'min-height') ?? '0'
  const length = /^([\d.]+)(px|rem)?$/.exec(value)
  assert.ok(length, `a min-height in px or rem, not ${value}`)
  return Number(length[1]) * (length[2] === 'rem' ? REM : 1)
}

async function settle() {
  for (let i = 0; i < 5; i++) await act(() => new Promise<void>((done) => setTimeout(done, 20)))
}

/** The Run page of a Completed Run whose branch can be merged, in a window of this width. */
async function openRunPage(t: TestContext, windowWidth = PHONE) {
  width = windowWidth
  Object.assign(globalThis, { innerWidth: width })
  const run = aRun({ state: 'completed', reached_file_changing_step: true })
  const answers: Record<string, unknown> = {
    [`/api/runs/${run.id}`]: run,
    [`/api/tasks/${run.task_id}/runs`]: [run],
    [`/api/tasks/${run.task_id}/pull-request`]: {
      available: true,
      url: null,
      disabled_reason: null,
      warning: null,
      title: 'The title',
      body: 'The body',
    },
    [`/api/runs/${run.id}/evidence`]: {
      files: [],
      added: 0,
      removed: 0,
      conflicts: [],
      conflicts_unchecked: null,
    },
  }
  t.mock.method(globalThis, 'fetch', (url: string) =>
    Promise.resolve(Response.json(answers[url] ?? null)),
  )
  const container = page.body.appendChild(new Node('div'))
  const root = createRoot(container as unknown as Element)
  const client = new QueryClient({ defaultOptions: { queries: { retry: false } } })
  t.after(async () => {
    await act(async () => root.unmount())
    client.clear()
    page.body.removeChild(container)
  })
  location.pathname = `/runs/${run.id}`
  await act(async () =>
    root.render(createElement(QueryClientProvider, { client }, createElement(RunPageHost))),
  )
  await settle()
  return container
}

const mergeButtons = (shown: Node) =>
  shown.findAll((n) => n.nodeName === 'BUTTON' && n.textContent === 'Merge')

/** Unfolds **Evidence**, which the stand-in cannot be pressed to do: React is told it opened. */
async function openEvidence(shown: Node) {
  const fold = shown.find((n) => n.attributes.class === 'run-evidence')
  assert.ok(fold, `no Evidence on the page: ${shown.textContent}`)
  // React keeps an element's props on it, under a name it makes up.
  const key = Object.keys(fold).find((name) => name.startsWith('__reactProps'))!
  const props = (fold as unknown as Record<string, { onToggle: (e: object) => void }>)[key]
  await act(async () => props.onToggle({ currentTarget: { open: true } }))
  await settle()
}

test('on a phone, Merge on the Run page of a Completed Run is at least 44px tall', async (t) => {
  const shown = await openRunPage(t)
  const merge = shown.find((n) => n.nodeName === 'BUTTON' && n.textContent === 'Merge')
  assert.ok(merge, `no Merge button on the page: ${shown.textContent}`)
  assert.ok(shown.find((n) => simple('.run-page.fits-phone', n) !== null), 'the phone layout')

  const height = minHeight(merge)

  assert.ok(height >= TAP_HEIGHT, `Merge has a min-height of ${height}px`)
})

test('on a phone, Merge in the Evidence of the Run page is at least 44px tall', async (t) => {
  const shown = await openRunPage(t)
  await openEvidence(shown)

  const heights = mergeButtons(shown).map(minHeight)

  assert.equal(heights.length, 2, 'Merge under the review notice, and in Evidence')
  assert.ok(
    heights.every((height) => height >= TAP_HEIGHT),
    `Merge has a min-height of ${heights.join('px and ')}px`,
  )
  // As large as the text of the other buttons of the phone layout.
  assert.deepEqual(
    mergeButtons(shown).map((button) => given(button, 'font-size')),
    ['1rem', '1rem'],
  )
})

test('in a wide window, Merge on the Run page keeps its compact size', async (t) => {
  const shown = await openRunPage(t, WIDE)

  assert.deepEqual(mergeButtons(shown).map(minHeight), [0])
  assert.deepEqual(
    mergeButtons(shown).map((button) => given(button, 'font-size')),
    [undefined],
  )
})
