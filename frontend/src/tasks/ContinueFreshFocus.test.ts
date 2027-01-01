import assert from 'node:assert/strict'
import { test, type TestContext } from 'node:test'
import { fileURLToPath } from 'node:url'
import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { act, createElement, type ComponentType } from 'react'
import { runnerImport } from 'vite'
import type { components } from '../api/schema.d.ts'

// The Task panel's Continue fresh itself, rendered by React on a stand-in for the browser that has
// only what the two need of it, and a browser's rule for the focus: a control that has it and is
// disabled or taken out of the page loses it to the body.

type Listener = (event: object) => void

class Node {
  nodeName: string
  nodeType: number
  nodeValue: string | null
  parentNode: Node | null = null
  childNodes: Node[] = []
  attributes: Record<string, string> = {}
  namespaceURI = 'http://www.w3.org/1999/xhtml'
  style = { setProperty() {} }
  listeners: { type: string; listener: Listener; capture: boolean }[] = []

  constructor(name: string, type = 1, text: string | null = null) {
    this.nodeName = name.toUpperCase()
    this.nodeType = type
    this.nodeValue = text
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
  get disabled() {
    return 'disabled' in this.attributes
  }
  addEventListener(type: string, listener: Listener, options?: boolean | { capture?: boolean }) {
    const capture = typeof options === 'object' ? !!options.capture : !!options
    this.listeners.push({ type, listener, capture })
  }
  removeEventListener(type: string, listener: Listener) {
    this.listeners = this.listeners.filter((l) => l.type !== type || l.listener !== listener)
  }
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
    if (child.contains(page.activeElement)) page.activeElement = page.body
    this.childNodes.splice(this.childNodes.indexOf(child), 1)
    child.parentNode = null
    return child
  }
  contains(node: Node | null) {
    for (let at = node; at; at = at.parentNode) if (at === this) return true
    return false
  }
  focus() {
    if (this.disabled || page.activeElement === this) return
    page.activeElement = this
    page.hears('focusin')
  }
  find(wanted: (node: Node) => boolean): Node | undefined {
    if (wanted(this)) return this
    for (const child of this.childNodes) {
      const found = child.find(wanted)
      if (found) return found
    }
  }
}

class Page extends Node {
  documentElement = new Node('html')
  body = this.documentElement.appendChild(new Node('body'))
  activeElement = this.body
  /** Tells the document's own listeners of something that happened in the page. */
  hears(type: string) {
    for (const l of this.listeners) if (l.type === type) l.listener.call(this, { type })
  }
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
Object.assign(globalThis, {
  window: Object.assign(globalThis, { HTMLIFrameElement: class {} }),
  document: page,
  IS_REACT_ACT_ENVIRONMENT: true,
})

/** Lets answers arrive and React draw them; then the browser takes the focus off what is disabled. */
async function settle() {
  await act(() => new Promise<void>((resolve) => setTimeout(resolve, 20)))
  if (page.activeElement.disabled) page.activeElement = page.body
}

/** Enter on what has the focus, which a browser makes a click of unless it is disabled. */
async function pressEnter() {
  const target = page.activeElement
  if (target.disabled) return
  const event = { type: 'click', target, bubbles: true, preventDefault() {} }
  const path: Node[] = []
  for (let at: Node | null = target; at; at = at.parentNode) path.push(at)
  const tell = (node: Node, capture: boolean) => {
    for (const l of node.listeners) {
      if (l.type === event.type && l.capture === capture) l.listener.call(node, event)
    }
  }
  await act(async () => {
    for (const node of path.toReversed()) tell(node, true)
    for (const node of path) tell(node, false)
  })
  await settle()
}

const { module } = await runnerImport<{ ContinueFresh: ComponentType<{ taskId: number }> }>(
  fileURLToPath(new URL('./ContinueFresh.tsx', import.meta.url)),
  { configFile: false, logLevel: 'error' },
)
// Only now, as it looks for a window when it loads.
const { createRoot } = await import('react-dom/client')

type ContinueFreshRead = components['schemas']['ContinueFreshRead']
type State = components['schemas']['ContinueFreshProgress']['state']
const pressed_at = '2027-01-01T10:00:00Z'

const underWay = (state: State, can_cancel: boolean): ContinueFreshRead => ({
  available: false,
  refusal: { code: 'under_way', message: 'Continue fresh is already under way.' },
  progress: { state, reason: null, note_id: null, can_cancel, pressed_at },
})

/**
 * The panel's Continue fresh for a Session that is at `continueFresh`. `presses` are the requests
 * its buttons made, each to be answered, `goesOnTo` has the server say something else of the
 * Session, or with null that it has none, and `goesUnreadable` has it fail to list the Sessions
 * until then.
 */
async function openPanel(t: TestContext, continueFresh: ContinueFreshRead | null) {
  const presses: { method: string; answer: (response: Response) => void }[] = []
  let unreadable = false
  t.mock.method(globalThis, 'fetch', (url: string, init?: RequestInit) => {
    const method = init?.method ?? 'GET'
    if (method !== 'GET') {
      return new Promise<Response>((answer) => presses.push({ method, answer }))
    }
    if (url === '/api/sessions') {
      if (unreadable) return Promise.resolve(new Response(null, { status: 500 }))
      const session = { task_id: 1, usage: null, continue_fresh: continueFresh }
      return Promise.resolve(Response.json(continueFresh ? [session] : []))
    }
    return Promise.resolve(Response.json({ shown: true, percentage: 70 }))
  })

  const container = page.body.appendChild(new Node('div'))
  const root = createRoot(container as unknown as Element)
  const client = new QueryClient()
  t.after(async () => {
    await act(async () => root.unmount())
    client.clear()
  })
  await act(async () =>
    root.render(
      createElement(
        QueryClientProvider,
        { client },
        createElement(module.ContinueFresh, { taskId: 1 }),
      ),
    ),
  )
  await settle()

  return {
    container,
    presses,
    /** What the server says from the next request on. */
    serverSays: (next: ContinueFreshRead) => {
      continueFresh = next
    },
    goesOnTo: async (next: ContinueFreshRead | null) => {
      continueFresh = next
      unreadable = false
      await act(() => client.invalidateQueries())
      await settle()
    },
    goesUnreadable: async () => {
      unreadable = true
      await act(() => client.invalidateQueries())
      await settle()
    },
  }
}

test('the keyboard focus stays on a button from the press of Continue fresh to its end', async (t) => {
  const { container, presses, serverSays, goesOnTo } = await openPanel(t, {
    available: true,
    refusal: null,
    progress: null,
  })

  const focusIsOn: Record<string, string> = {}
  const markedDisabled: Record<string, string | undefined> = {}
  const look = (when: string) => {
    focusIsOn[when] = page.activeElement.nodeName
    markedDisabled[when] = button.attributes['aria-disabled']
  }

  const button = container.find((node) => node.nodeName === 'BUTTON')!
  assert.equal(button.textContent, 'Continue fresh')
  button.focus()
  look('before the press')
  await pressEnter()
  assert.equal(presses.length, 1, 'Enter pressed Continue fresh')
  look('while cdeck has not answered')
  // Twice: a press that does nothing mustn't let the next one through.
  if (page.activeElement.textContent !== 'Cancel') await pressEnter()
  if (page.activeElement.textContent !== 'Cancel') await pressEnter()

  serverSays(underWay('writing_handoff', true))
  presses[0].answer(new Response(null, { status: 204 }))
  await settle()
  assert.ok(container.find((node) => node.textContent === 'Writing the handoff…'))
  look('while the handoff is written')
  if (page.activeElement.textContent !== 'Cancel') await pressEnter()

  await goesOnTo(underWay('clearing', false))
  look('while the conversation is cleared')
  await pressEnter()

  // The fresh conversation is at work on the Note, so it can't be pressed yet.
  await goesOnTo({
    available: false,
    refusal: { code: 'mid_turn', message: 'Wait until Claude Code has ended its turn.' },
    progress: { state: 'done', reason: null, note_id: 5, can_cancel: false, pressed_at },
  })
  look('once it is done')
  await pressEnter()

  assert.deepEqual(focusIsOn, {
    'before the press': 'BUTTON',
    'while cdeck has not answered': 'BUTTON',
    'while the handoff is written': 'BUTTON',
    'while the conversation is cleared': 'BUTTON',
    'once it is done': 'BUTTON',
  })
  assert.deepEqual(markedDisabled, {
    'before the press': undefined,
    'while cdeck has not answered': 'true',
    'while the handoff is written': 'true',
    'while the conversation is cleared': 'true',
    'once it is done': 'true',
  })
  assert.equal(presses.length, 1, 'Enter does nothing while it can’t be pressed')
})

/** The panel of a Task whose handoff is being written, with the keyboard focus on Cancel. */
async function shownOnCancel(t: TestContext) {
  const { container, presses, goesOnTo } = await openPanel(t, underWay('writing_handoff', true))
  const cancel = container.find((n) => n.nodeName === 'BUTTON' && n.textContent === 'Cancel')
  assert.ok(cancel, 'Cancel is offered')
  cancel.focus()
  return {
    cancel,
    presses,
    alert: () => container.find((n) => n.attributes.role === 'alert')?.textContent,
    async goesOnTo(next: ContinueFreshRead) {
      await goesOnTo(next)
      assert.ok(!container.contains(cancel), 'Cancel is gone')
    },
  }
}

const cancelled: ContinueFreshRead = {
  available: true,
  refusal: null,
  progress: {
    state: 'stopped',
    reason: { code: 'cancelled', message: 'Cancelled.' },
    note_id: null,
    can_cancel: false,
    pressed_at,
  },
}

/** What has the keyboard focus: its element, and its words unless it is the whole page. */
const focused = () => {
  const { nodeName, textContent } = page.activeElement
  return nodeName === 'BODY' ? 'BODY' : `${nodeName} ${textContent}`
}

for (const [how, next, label] of [
  ['is cancelled from elsewhere', cancelled, 'Continue fresh'],
  ["can't be cancelled any more", underWay('clearing', false), 'Clearing the conversation…'],
] as const) {
  test(`the keyboard focus on Cancel moves to Continue fresh once that ${how}`, async (t) => {
    const shown = await shownOnCancel(t)

    await shown.goesOnTo(next)

    assert.equal(focused(), `BUTTON ${label}`)
  })
}

test('the keyboard focus on a refused Cancel moves to Continue fresh once that ends', async (t) => {
  const shown = await shownOnCancel(t)
  await pressEnter()
  assert.deepEqual(
    shown.presses.map((press) => press.method),
    ['DELETE'],
    'Enter pressed Cancel',
  )
  shown.presses[0].answer(new Response(null, { status: 409 }))
  await settle()
  assert.equal(shown.alert(), 'DELETE /api/tasks/1/continue-fresh failed: 409')
  assert.ok(page.activeElement === shown.cancel, 'Cancel is still there, and keeps the focus')

  await shown.goesOnTo(cancelled)

  assert.equal(shown.alert(), undefined)
  assert.equal(focused(), 'BUTTON Continue fresh')
})

test('the keyboard focus moves from a pressed Cancel to Continue fresh', async (t) => {
  const shown = await shownOnCancel(t)
  await pressEnter()
  assert.deepEqual(
    shown.presses.map((press) => press.method),
    ['DELETE'],
    'Enter pressed Cancel',
  )
  const whileAsked = focused()
  await pressEnter()
  assert.equal(shown.presses.length, 1, 'Enter does nothing while cdeck has not answered')

  shown.presses[0].answer(new Response(null, { status: 204 }))
  await shown.goesOnTo(cancelled)

  assert.deepEqual(
    { whileAsked, onceCancelled: focused() },
    { whileAsked: 'BUTTON Cancelling…', onceCancelled: 'BUTTON Continue fresh' },
  )
})

test('the end of Continue fresh takes no focus that was not on Cancel', async (t) => {
  const shown = await shownOnCancel(t)
  const elsewhere = page.body.appendChild(new Node('input'))
  t.after(() => page.body.removeChild(elsewhere))
  elsewhere.focus()

  await shown.goesOnTo(cancelled)

  assert.ok(page.activeElement === elsewhere)
})

test('the keyboard focus moves from Cancel only once, not again as the panel is redrawn', async (t) => {
  const shown = await shownOnCancel(t)
  await shown.goesOnTo(underWay('clearing', false))
  const button = page.activeElement
  assert.equal(focused(), 'BUTTON Clearing the conversation…')
  const elsewhere = page.body.appendChild(new Node('input'))
  t.after(() => page.body.removeChild(elsewhere))
  elsewhere.focus()

  await shown.goesOnTo(cancelled)

  assert.equal(button.textContent, 'Continue fresh', 'the panel was redrawn')
  assert.ok(page.activeElement === elsewhere)
})

const ready: ContinueFreshRead = { available: true, refusal: null, progress: null }

test('the keyboard focus is on Continue fresh after the Sessions could not be read for a while', async (t) => {
  const { container, goesOnTo, goesUnreadable } = await openPanel(t, ready)
  container.find((node) => node.nodeName === 'BUTTON')!.focus()
  assert.equal(focused(), 'BUTTON Continue fresh')

  await goesUnreadable()
  await goesOnTo(ready)

  assert.ok(container.find((node) => node.nodeName === 'BUTTON'), 'Continue fresh is shown')
  assert.equal(focused(), 'BUTTON Continue fresh')
})

test('the keyboard focus on Cancel is on the button beside it after the Sessions could not be read', async (t) => {
  const { container, goesOnTo, goesUnreadable } = await openPanel(
    t,
    underWay('writing_handoff', true),
  )
  container.find((n) => n.nodeName === 'BUTTON' && n.textContent === 'Cancel')!.focus()

  await goesUnreadable()
  await goesUnreadable()
  assert.equal(focused(), 'BODY')
  assert.equal(container.textContent, '', 'nothing is said of a Session that ended')
  await goesOnTo(underWay('writing_handoff', true))

  assert.equal(focused(), 'BUTTON Writing the handoff…')
})

test('the Sessions being read again takes no focus the user has moved meanwhile', async (t) => {
  const { goesOnTo, goesUnreadable, container } = await openPanel(t, ready)
  container.find((node) => node.nodeName === 'BUTTON')!.focus()
  await goesUnreadable()
  const elsewhere = page.body.appendChild(new Node('input'))
  elsewhere.focus()

  await goesOnTo(ready)

  assert.ok(page.activeElement === elsewhere)
  // Nor later, once nothing has it.
  page.body.removeChild(elsewhere)
  await goesOnTo(underWay('clearing', false))
  assert.equal(focused(), 'BODY')
})

for (const [what, leave] of [
  [
    'has moved on and then off again',
    () => {
      const elsewhere = page.body.appendChild(new Node('input'))
      elsewhere.focus()
      page.body.removeChild(elsewhere)
    },
  ],
  ['has clicked on plain text', () => page.hears('pointerdown')],
] as const) {
  test(`the Sessions being read again gives no focus to Continue fresh once the user ${what}`, async (t) => {
    const { goesOnTo, goesUnreadable, container } = await openPanel(t, ready)
    container.find((node) => node.nodeName === 'BUTTON')!.focus()
    await goesUnreadable()
    leave()
    assert.equal(focused(), 'BODY')

    await goesUnreadable()
    await goesOnTo(ready)

    assert.ok(container.find((node) => node.nodeName === 'BUTTON'), 'Continue fresh is shown')
    assert.equal(focused(), 'BODY')
  })
}

test('the keyboard focus is not given to the button of a later Session', async (t) => {
  const { goesOnTo, goesUnreadable, container } = await openPanel(t, ready)
  container.find((node) => node.nodeName === 'BUTTON')!.focus()
  await goesUnreadable()

  // The Session has ended, and then the Task has a new one.
  await goesOnTo(null)
  await goesOnTo(ready)

  assert.ok(container.find((node) => node.nodeName === 'BUTTON'), 'Continue fresh is shown')
  assert.equal(focused(), 'BODY')
})
