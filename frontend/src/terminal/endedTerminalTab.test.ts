import assert from 'node:assert/strict'
import { test, type TestContext } from 'node:test'
import { fileURLToPath } from 'node:url'
import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { act, createElement, type ComponentType } from 'react'
import { runnerImport } from 'vite'

// The Terminal's screen with the real xterm.js, between two buttons, on a stand-in for the browser
// that has only what the two need of it, and a browser's rule for Tab: unless the page prevents it,
// it moves the focus to the next control that takes it.

type KeyPress = { type: string; defaultPrevented: boolean; [name: string]: unknown }
type Listener = (event: KeyPress) => void

class Node {
  nodeName: string
  nodeType: number
  nodeValue: string | null
  parentNode: Node | null = null
  childNodes: Node[] = []
  attributes: Record<string, string> = {}
  namespaceURI = 'http://www.w3.org/1999/xhtml'
  style = { setProperty() {} }
  classList = { add() {}, remove() {}, toggle() {}, contains: () => false }
  dataset = {}
  listeners: { type: string; listener: Listener; capture: boolean }[] = []
  value = ''
  tabIndex: number
  disabled = false
  isConnected = true
  // Any size but 0, which xterm.js would divide by for a character.
  offsetWidth = 320
  offsetHeight = 20

  constructor(name: string, type = 1, text: string | null = null) {
    this.nodeName = name.toUpperCase()
    this.nodeType = type
    this.nodeValue = text
    this.tabIndex = ['button', 'textarea'].includes(name) ? 0 : -1
  }
  get tagName() {
    return this.nodeName
  }
  get ownerDocument() {
    return page
  }
  get parentElement() {
    return this.parentNode
  }
  get children() {
    return this.childNodes
  }
  get firstChild() {
    return this.childNodes[0] ?? null
  }
  set textContent(text: string) {
    this.childNodes = text === '' ? [] : [new Node('#text', 3, text)]
  }
  addEventListener(type: string, listener: Listener, options?: boolean | { capture?: boolean }) {
    const capture = typeof options === 'object' ? !!options.capture : !!options
    this.listeners.push({ type, listener, capture })
  }
  removeEventListener(type: string, listener: Listener) {
    this.listeners = this.listeners.filter((l) => l.type !== type || l.listener !== listener)
  }
  dispatch(type: string, fields: object = {}): KeyPress {
    const event: KeyPress = {
      type,
      target: this,
      defaultPrevented: false,
      preventDefault: () => (event.defaultPrevented = true),
      stopPropagation() {},
      ...fields,
    }
    for (const l of this.listeners) if (l.type === type) l.listener.call(this, event)
    return event
  }
  setAttribute(name: string, value: string) {
    this.attributes[name] = String(value)
  }
  removeAttribute(name: string) {
    delete this.attributes[name]
  }
  append(...children: Node[]) {
    for (const child of children) this.appendChild(child)
  }
  prepend(child: Node) {
    this.insertBefore(child, this.firstChild)
  }
  replaceChildren(...children: Node[]) {
    this.childNodes = []
    this.append(...children)
  }
  appendChild(child: Node) {
    return this.insertBefore(child, null)
  }
  insertBefore(child: Node, before: Node | null): Node {
    if (child.nodeName === '#FRAGMENT') {
      for (const inner of [...child.childNodes]) this.insertBefore(inner, before)
      return child
    }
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
  remove() {
    this.parentNode?.removeChild(this)
  }
  getBoundingClientRect() {
    return { left: 0, top: 0, width: 0, height: 0 }
  }
  select() {}
  // Asked only for where a swipe is to scroll, which is nothing here.
  querySelector() {
    return this
  }
  focus() {
    const before = page.activeElement
    if (this.disabled || before === this) return
    page.activeElement = this
    before.dispatch('blur')
    this.dispatch('focus')
  }
  blur() {
    if (page.activeElement === this) page.body.focus()
  }
  all(): Node[] {
    return [this, ...this.childNodes.flatMap((child) => child.all())]
  }
}

class Page extends Node {
  documentElement = new Node('html')
  head = this.documentElement.appendChild(new Node('head'))
  body = this.documentElement.appendChild(new Node('body'))
  activeElement = this.body
  visibilityState = 'visible'
  get defaultView() {
    return globalThis
  }
  hasFocus() {
    return true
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
  createDocumentFragment() {
    return new Node('#fragment', 11)
  }
}

/** The server's end of the Terminal's connection. */
class Socket {
  static OPEN = 1
  static last: Socket
  readyState = 1
  sent: string[] = []
  onmessage: ((event: { data: unknown }) => void) | null = null
  onclose: (() => void) | null = null
  constructor() {
    Socket.last = this
  }
  send(data: string | Uint8Array) {
    if (typeof data !== 'string') this.sent.push(new TextDecoder().decode(data))
  }
  close() {}
}

class Observer {
  observe() {}
  disconnect() {}
}

const page: Page = new Page('#document', 9)
const events = new Node('window')
Object.assign(globalThis, {
  window: Object.assign(globalThis, {
    HTMLIFrameElement: class {},
    devicePixelRatio: 1,
    addEventListener: events.addEventListener.bind(events),
    removeEventListener: events.removeEventListener.bind(events),
    location: { href: 'http://cdeck.test/' },
    matchMedia: () => ({
      matches: false,
      addListener() {},
      removeListener() {},
      addEventListener() {},
      removeEventListener() {},
    }),
    getComputedStyle: () => ({
      getPropertyValue: (name: string) => (/^(width|height)$/.test(name) ? '400px' : '0'),
    }),
    requestAnimationFrame: (run: () => void) => setTimeout(run, 0),
    cancelAnimationFrame: clearTimeout,
  }),
  document: page,
  WebSocket: Socket,
  ResizeObserver: Observer,
  IntersectionObserver: Observer,
  MutationObserver: Observer,
  // The Task and the Agents, which the screen needs for its newline only, are never read.
  fetch: () => new Promise(() => {}),
  IS_REACT_ACT_ENVIRONMENT: true,
})

const settle = () => act(() => new Promise<void>((resolve) => setTimeout(resolve, 20)))

/** Tab, or Shift+Tab, on what has the focus. */
function pressTab(shiftKey = false) {
  const from = page.activeElement
  const modifiers = { shiftKey, ctrlKey: false, altKey: false, metaKey: false }
  const key = { key: 'Tab', code: 'Tab', keyCode: 9, ...modifiers }
  if (from.dispatch('keydown', key).defaultPrevented) return
  const stops = page.body.all().filter((n) => n === from || (n.tabIndex >= 0 && !n.disabled))
  stops.at((stops.indexOf(from) + (shiftKey ? -1 : 1)) % stops.length)?.focus()
}

const { module } = await runnerImport<{ TerminalScreen: ComponentType<Record<string, unknown>> }>(
  fileURLToPath(new URL('./TerminalScreen.tsx', import.meta.url)),
  // xterm.js through Vite too, for its modules rather than its CommonJS files.
  {
    configFile: false,
    logLevel: 'error',
    environments: { inline: { resolve: { noExternal: [/^@xterm\//], mainFields: ['module'] } } },
    plugins: [
      {
        name: 'no-styles',
        enforce: 'pre',
        resolveId: (id) => (id.endsWith('.css') ? '\0no-styles' : undefined),
        load: (id) => (id === '\0no-styles' ? '' : undefined),
      },
    ],
  },
)
// Only now, as it looks for a window when it loads.
const { createRoot } = await import('react-dom/client')

/** A Terminal between two buttons, still connecting and having the focus. */
async function show(t: TestContext) {
  const before = page.body.appendChild(new Node('button'))
  const place = page.body.appendChild(new Node('div'))
  const after = page.body.appendChild(new Node('button'))
  const client = new QueryClient()
  const root = createRoot(place as unknown as Element)
  t.after(async () => {
    await act(async () => root.unmount())
    client.clear()
    page.body.replaceChildren()
    page.activeElement = page.body
  })
  const statuses: unknown[] = []
  const onStatus = (status: unknown) => statuses.push(status)
  const screen = createElement(module.TerminalScreen, {
    taskId: 1,
    readOnly: false,
    onStatus,
    onPasteFiles() {},
  })
  await act(async () => root.render(createElement(QueryClientProvider, { client }, screen)))
  const input = place.all().find((n) => n.attributes['aria-label'] === 'Terminal input')
  assert.ok(input, 'xterm.js has made its input')
  assert.equal(page.activeElement, input)
  const socket = Socket.last
  /** The server's last word, and the end of the connection. */
  const close = async (message: object) => {
    socket.onmessage?.({ data: JSON.stringify(message) })
    socket.onclose?.()
    await settle()
  }
  const focused = () =>
    new Map([[before, 'before'], [input, 'Terminal input'], [after, 'after']]).get(page.activeElement)
  return { before, input, after, socket, statuses, close, focused }
}

/** The same, once it shows its Session live. */
async function showLive(t: TestContext) {
  const terminal = await show(t)
  const { socket, statuses, close } = terminal
  socket.onmessage?.({ data: new TextEncoder().encode('\x1b[?1049hhello').buffer })
  await settle()
  assert.deepEqual(statuses, [null])
  const endSession = async () => {
    await close({ type: 'ended' })
    assert.deepEqual(statuses, [null, { kind: 'ended' }])
  }
  return { ...terminal, endSession }
}

test('while the Session is live, Tab and Shift+Tab go to it and the focus stays', async (t) => {
  const { socket, focused } = await showLive(t)
  pressTab()
  pressTab(true)
  assert.deepEqual(socket.sent, ['\t', '\x1b[Z'])
  assert.equal(focused(), 'Terminal input')
})

test('while it is connecting, Tab does not take the focus away from who is typing', async (t) => {
  const { focused } = await show(t)
  pressTab()
  pressTab(true)
  assert.equal(focused(), 'Terminal input')
})

test('while it is reconnecting, Tab does not take the focus away from who is typing', async (t) => {
  const { before, socket, focused } = await showLive(t)
  socket.onclose?.()
  await settle()
  pressTab()
  assert.equal(focused(), 'Terminal input')
  // It stays a Tab stop, for the Session that comes back.
  before.focus()
  pressTab()
  assert.equal(focused(), 'Terminal input')
})

test('once the Session has ended, tabbing forward gets past the Terminal', async (t) => {
  const { before, endSession, focused } = await showLive(t)
  await endSession()
  before.focus()
  // Whether the input is still a stop on the way or not.
  pressTab()
  if (focused() === 'Terminal input') pressTab()
  assert.equal(focused(), 'after')
})

test('once the Session has ended, tabbing backward gets past the Terminal', async (t) => {
  const { after, endSession, focused } = await showLive(t)
  await endSession()
  after.focus()
  pressTab(true)
  if (focused() === 'Terminal input') pressTab(true)
  assert.equal(focused(), 'before')
})

// Nothing would show the focus there: the input is out of sight, with no ring, and so is the cursor.
test('once the Session has ended, the Terminal is not a Tab stop', async (t) => {
  const { before, endSession, focused } = await showLive(t)
  await endSession()
  before.focus()
  pressTab()
  assert.equal(focused(), 'after')
  pressTab(true)
  assert.equal(focused(), 'before')
})

// As after a click on it, or once a menu or dialog of the bar gives the focus back.
test('once the Session has ended, Tab leaves a Terminal that was given the focus', async (t) => {
  const { input, endSession, focused } = await showLive(t)
  await endSession()
  input.focus()
  pressTab()
  assert.equal(focused(), 'after')
})

for (const reason of ['no_session', 'task_not_found']) {
  test(`with nothing to connect to (${reason}), Tab leaves the Terminal`, async (t) => {
    const { before, input, statuses, close, focused } = await show(t)
    await close({ type: 'error', reason, message: 'Nothing to show' })
    assert.deepEqual(statuses, [{ kind: reason }])
    before.focus()
    pressTab()
    assert.equal(focused(), 'after')
    input.focus()
    pressTab()
    assert.equal(focused(), 'after')
  })
}
