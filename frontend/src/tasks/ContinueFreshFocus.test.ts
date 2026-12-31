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
    if (!this.disabled) page.activeElement = this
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

const underWay = (state: State, can_cancel: boolean): ContinueFreshRead => ({
  available: false,
  refusal: { code: 'under_way', message: 'Continue fresh is already under way.' },
  progress: { state, reason: null, note_id: null, can_cancel },
})

/**
 * The panel's Continue fresh for a Session that is at `continueFresh`. `presses` are the requests
 * its buttons made, each to be answered, and `goesOnTo` has the server say something else of the
 * Session.
 */
async function openPanel(t: TestContext, continueFresh: ContinueFreshRead) {
  const presses: { method: string; answer: (response: Response) => void }[] = []
  t.mock.method(globalThis, 'fetch', (url: string, init?: RequestInit) => {
    const method = init?.method ?? 'GET'
    if (method !== 'GET') {
      return new Promise<Response>((answer) => presses.push({ method, answer }))
    }
    if (url === '/api/sessions') {
      return Promise.resolve(
        Response.json([{ task_id: 1, usage: null, continue_fresh: continueFresh }]),
      )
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
    goesOnTo: async (next: ContinueFreshRead) => {
      continueFresh = next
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
    progress: { state: 'done', reason: null, note_id: 5, can_cancel: false },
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

/** The panel while the handoff is written, with Enter pressed on Cancel and not yet answered. */
async function pressCancel(t: TestContext) {
  const panel = await openPanel(t, underWay('writing_handoff', true))
  const [button, cancel] = panel.container.findAll((node) => node.nodeName === 'BUTTON')
  assert.equal(button.textContent, 'Writing the handoff…')
  assert.equal(cancel.textContent, 'Cancel')
  cancel.focus()
  await pressEnter()
  // Twice: a Cancel that can't be pressed for now mustn't be sent again.
  await pressEnter()
  assert.deepEqual(
    panel.presses.map((press) => press.method),
    ['DELETE'],
    'Enter pressed Cancel, once',
  )
  return { ...panel, button }
}

test('the keyboard focus goes from Cancel to the main button once it is cancelled', async (t) => {
  const { container, presses, serverSays, button } = await pressCancel(t)
  const whilePending = page.activeElement.nodeName

  serverSays({
    available: true,
    refusal: null,
    progress: {
      state: 'stopped',
      reason: { code: 'cancelled', message: 'Cancelled, so no Note is saved.' },
      note_id: null,
      can_cancel: false,
    },
  })
  presses[0].answer(new Response(null, { status: 204 }))
  await settle()
  const buttons = container.findAll((node) => node.nodeName === 'BUTTON')
  assert.deepEqual(
    buttons.map((node) => node.textContent),
    ['Continue fresh'],
    'Cancel has gone',
  )

  assert.deepEqual(
    {
      'while cdeck has not answered': whilePending,
      'once it is cancelled': page.activeElement.nodeName,
    },
    { 'while cdeck has not answered': 'BUTTON', 'once it is cancelled': 'BUTTON' },
  )
  assert.ok(page.activeElement === button, 'the main button has the focus')
})

test('the keyboard focus stays on a button when Cancel is refused', async (t) => {
  const { container, presses } = await pressCancel(t)
  presses[0].answer(Response.json({ message: 'It is too late to cancel.' }, { status: 409 }))
  await settle()
  assert.ok(container.find((node) => node.textContent === 'It is too late to cancel.'))
  assert.equal(page.activeElement.nodeName, 'BUTTON')
  assert.equal(page.activeElement.textContent, 'Cancel', 'Cancel is still there, and keeps it')
})

test('the keyboard focus goes to the main button when it gets too late to cancel', async (t) => {
  const { container, goesOnTo } = await openPanel(t, underWay('writing_handoff', true))
  const [button, cancel] = container.findAll((node) => node.nodeName === 'BUTTON')
  cancel.focus()

  await goesOnTo(underWay('clearing', false))

  assert.equal(button.textContent, 'Clearing the conversation…')
  assert.equal(page.activeElement.nodeName, 'BUTTON')
  assert.ok(page.activeElement === button, 'the main button has the focus')
})

test('the keyboard focus stays where it is when Cancel goes without it', async (t) => {
  const { container, goesOnTo } = await openPanel(t, underWay('writing_handoff', true))
  const [, cancel] = container.findAll((node) => node.nodeName === 'BUTTON')
  // It had the focus once, which the user has since moved on.
  cancel.focus()
  const elsewhere = page.body.appendChild(new Node('input'))
  elsewhere.focus()

  await goesOnTo(underWay('clearing', false))

  assert.ok(!container.find((node) => node.textContent === 'Cancel'), 'Cancel has gone')
  assert.ok(page.activeElement === elsewhere, 'the focus has not moved')
})
