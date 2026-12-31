import assert from 'node:assert/strict'
import { after, test } from 'node:test'
import { fileURLToPath } from 'node:url'
import {
  MutationCache,
  QueryClient,
  QueryClientProvider,
  QueryObserver,
} from '@tanstack/react-query'
import { act, createElement, useState, type ComponentType } from 'react'
import { runnerImport } from 'vite'

// Quick capture itself, rendered by React on a stand-in for the browser that has only what the
// two need of it, at a phone's width, so that Back closes what is open.

type Listener = (event: object) => void

/** Listeners by event, told in the order they were added. */
class Target {
  listeners: { type: string; listener: Listener; capture: boolean }[] = []

  addEventListener(type: string, listener: Listener, options?: boolean | { capture?: boolean }) {
    const capture = typeof options === 'object' ? !!options.capture : !!options
    this.listeners.push({ type, listener, capture })
  }
  removeEventListener(type: string, listener: Listener) {
    this.listeners = this.listeners.filter((l) => l.type !== type || l.listener !== listener)
  }
  tell(event: { type: string }, capture: boolean) {
    for (const l of this.listeners) {
      if (l.type === event.type && l.capture === capture) l.listener.call(this, event)
    }
  }
}

class Node extends Target {
  nodeName: string
  nodeType: number
  nodeValue: string | null
  parentNode: Node | null = null
  childNodes: Node[] = []
  attributes: Record<string, string> = {}
  namespaceURI = 'http://www.w3.org/1999/xhtml'
  style = { setProperty() {} }
  value = ''

  constructor(name: string, type = 1, text: string | null = null) {
    super()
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
  get options() {
    return this.childNodes
  }
  get textContent(): string {
    return this.nodeValue ?? this.childNodes.map((child) => child.textContent).join('')
  }
  set textContent(text: string) {
    this.childNodes = text === '' ? [] : [new Node('#text', 3, text)]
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
    this.childNodes.splice(this.childNodes.indexOf(child), 1)
    child.parentNode = null
    return child
  }
  focus() {}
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
  body = new Node('body')
  activeElement = this.body
  oninput = null // React looks for it, to know that there are input events
  get defaultView() {
    return browser
  }
  createElement(name: string) {
    return new Node(name)
  }
  createTextNode(text: string) {
    return new Node('#text', 3, text)
  }
}

/** The tab's history, which moves later and then says so, as a browser's does. */
class History {
  scrollRestoration = 'auto'
  entries: unknown[] = [null]
  at = 0
  get state() {
    return this.entries[this.at]
  }
  pushState(state: unknown) {
    this.entries.splice(++this.at, Infinity, state)
  }
  go(by: number) {
    setTimeout(() => {
      this.at += by
      browser.tell({ type: 'popstate', isTrusted: true } as { type: string }, false)
    })
  }
}

const page = new Page('#document', 9)
const browser = Object.assign(new Target(), {
  document: page,
  history: new History(),
  location: { pathname: '/', protocol: 'http:' },
  innerWidth: 390,
  matchMedia: (query: string) =>
    Object.assign(new Target(), { matches: query.includes('max-width') }),
  HTMLIFrameElement: class {},
})
Object.assign(globalThis, { window: browser, document: page, IS_REACT_ACT_ENVIRONMENT: true })

/** Has `event` happen at `node`, and React hear of it. */
function fire(node: Node, type: string, more: object = {}) {
  const event = { type, target: node, bubbles: true, preventDefault() {}, ...more }
  const path: Target[] = [browser]
  for (let at: Node | null = node; at; at = at.parentNode) path.splice(1, 0, at)
  for (const target of path) target.tell(event, true)
  for (const target of path.reverse()) target.tell(event, false)
}

/** Lets what was put off, such as a move in the history, happen. */
const settle = () => act(() => new Promise<void>((resolve) => setTimeout(resolve, 20)))

type Props = { projects: never[]; defaultProjectId: null; onClose: () => void }
const { module } = await runnerImport<{ QuickCapture: ComponentType<Props> }>(
  fileURLToPath(new URL('./QuickCapture.tsx', import.meta.url)),
  { configFile: false, logLevel: 'error' },
)
// Only now, as it looks for a window when it loads.
const { createRoot } = await import('react-dom/client')

const realFetch = globalThis.fetch
after(() => {
  globalThis.fetch = realFetch
})

/** Quick capture as the pages have it, with an Idea in it whose save cdeck hasn't answered yet. */
async function savingAnIdea() {
  let answer: (response: Response) => void = () => {}
  globalThis.fetch = (_url, init) =>
    new Promise<Response>((resolve, reject) => {
      answer = resolve
      init?.signal?.addEventListener('abort', () => reject(init.signal!.reason))
    })

  function Host() {
    const [capturing, setCapturing] = useState(true)
    const onClose = () => setCapturing(false)
    return capturing
      ? createElement(module.QuickCapture, { projects: [], defaultProjectId: null, onClose })
      : null
  }
  const container = new Node('div')
  const root = createRoot(container as unknown as Element)
  const mutationCache = new MutationCache()
  const client = new QueryClient({ mutationCache })
  await act(async () =>
    root.render(createElement(QueryClientProvider, { client }, createElement(Host))),
  )
  await settle()

  const box = () => container.find((node) => node.nodeName === 'TEXTAREA')
  const button = (label: string) =>
    container.find((node) => node.nodeName === 'BUTTON' && node.textContent === label)
  await act(async () => {
    box()!.value = 'Water the plants'
    fire(box()!, 'input')
  })
  await act(async () => fire(container.find((node) => node.nodeName === 'FORM')!, 'submit'))
  await settle()
  assert.ok(button('Capturing…'), 'the Idea is being saved')

  return {
    client,
    box,
    button,
    alert: () => container.find((node) => node.attributes.role === 'alert')?.textContent,
    async refuse() {
      answer(Response.json({ message: 'The database is locked' }, { status: 503 }))
      await settle()
    },
    async accept() {
      answer(Response.json({ id: 1 }, { status: 201 }))
      await settle()
    },
    async leave() {
      await act(async () => root.unmount())
      await settle()
      client.clear()
    },
  }
}

type Capture = Awaited<ReturnType<typeof savingAnIdea>>

const waysToClose: [string, (capture: Capture) => void][] = [
  ['Cancel', ({ button }) => fire(button('Cancel')!, 'click')],
  ['Escape', () => fire(page, 'keydown', { key: 'Escape' })],
  ['Back', () => browser.history.go(-1)],
]

for (const [way, close] of waysToClose) {
  test(`${way} while an Idea is saved loses neither it nor the reason if the save fails`, async (t) => {
    const capture = await savingAnIdea()
    t.after(capture.leave)

    await act(async () => close(capture))
    await settle()
    assert.deepEqual(browser.history.state, { depth: 1 }, 'Back still has an entry to leave')
    await capture.refuse()

    assert.deepEqual(
      { idea: capture.box()?.value, reason: capture.alert() },
      { idea: 'Water the plants', reason: 'Could not save the Idea: The database is locked' },
    )
  })

  test(`${way} closes quick capture once a save has failed`, async (t) => {
    const capture = await savingAnIdea()
    t.after(capture.leave)
    await capture.refuse()
    assert.equal(capture.box()?.value, 'Water the plants')
    assert.equal(capture.alert(), 'Could not save the Idea: The database is locked')

    await act(async () => close(capture))
    await settle()

    assert.equal(capture.box(), undefined)
  })
}

test('quick capture closes by itself once the Idea is saved', async (t) => {
  const capture = await savingAnIdea()
  t.after(capture.leave)
  await capture.accept()
  assert.equal(capture.box(), undefined)
})

test('quick capture can be closed once the save has taken too long', async (t) => {
  const limit = new AbortController()
  const timeout = t.mock.method(AbortSignal, 'timeout', () => limit.signal)
  const capture = await savingAnIdea()
  t.after(capture.leave)
  assert.deepEqual(timeout.mock.calls[0]?.arguments, [15_000])

  await act(async () => limit.abort(new DOMException('Too slow', 'TimeoutError')))
  await settle()
  assert.equal(capture.box()?.value, 'Water the plants')
  assert.match(capture.alert() ?? '', /didn't answer in time/)

  await act(async () => fire(capture.button('Cancel')!, 'click'))
  assert.equal(capture.box(), undefined)
})

test('a saved Idea closes quick capture though the reloads after it get no answer', async (t) => {
  const capture = await savingAnIdea()
  t.after(capture.leave)
  // A board on screen, whose reload never answers.
  let loads = 0
  const board = new QueryObserver(capture.client, {
    queryKey: ['board'],
    queryFn: () => (loads++ === 0 ? Promise.resolve([]) : new Promise<never[]>(() => {})),
  })
  t.after(board.subscribe(() => {}))
  await settle()

  await capture.accept()

  assert.equal(loads, 2)
  assert.equal(capture.box(), undefined)
})
