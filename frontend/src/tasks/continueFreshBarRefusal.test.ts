import assert from 'node:assert/strict'
import { after, test } from 'node:test'
import { fileURLToPath } from 'node:url'
import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { act, createElement, Fragment, type ReactNode } from 'react'
import { runnerImport } from 'vite'

// Continue fresh in the bar itself, rendered by React on a stand-in for the browser that has only
// what the two need of it, with cdeck's answers as the test sets them.

type Listener = (event: object) => void

class Node {
  nodeName: string
  nodeType: number
  nodeValue: string | null
  parentNode: Node | null = null
  childNodes: Node[] = []
  attributes: Record<string, string> = {}
  listeners: { type: string; listener: Listener; capture: boolean }[] = []
  namespaceURI = 'http://www.w3.org/1999/xhtml'
  style = { setProperty() {} }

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
    this.childNodes.splice(this.childNodes.indexOf(child), 1)
    child.parentNode = null
    return child
  }
  contains(node: Node): boolean {
    return this === node || this.childNodes.some((child) => child.contains(node))
  }
  find(wanted: (node: Node) => boolean): Node | undefined {
    if (wanted(this)) return this
    for (const child of this.childNodes) {
      const found = child.find(wanted)
      if (found) return found
    }
  }
}

const page = Object.assign(new Node('#document', 9), {
  documentElement: new Node('html'),
  body: new Node('body'),
  activeElement: null,
  createElement: (name: string) => new Node(name),
  createElementNS: (_namespace: string, name: string) => new Node(name),
  createTextNode: (text: string) => new Node('#text', 3, text),
})
const browser = Object.assign(new Node('#window'), {
  document: page,
  location: { protocol: 'http:' },
  clearTimeout,
  setTimeout,
  HTMLIFrameElement: class {},
})
Object.assign(page, { defaultView: browser })
Object.assign(globalThis, { window: browser, document: page, IS_REACT_ACT_ENVIRONMENT: true })

/** Lets the requests under way be answered, and what comes of them be shown. */
const settle = () => act(() => new Promise<void>((resolve) => setTimeout(resolve, 20)))

type Bar = { useContinueFreshBar(taskId: number): { control: ReactNode; line: ReactNode } }
const { module } = await runnerImport<Bar>(
  fileURLToPath(new URL('./ContinueFreshBar.tsx', import.meta.url)),
  { configFile: false, logLevel: 'error' },
)
// Only now, as it looks for a window when it loads.
const { createRoot } = await import('react-dom/client')

const realFetch = globalThis.fetch
after(() => {
  globalThis.fetch = realFetch
})

type Progress = { state: string; can_cancel?: boolean; reason?: object | null } | null

/** The bar of a Task whose Context is full, on which every press is refused with a bare 409. */
async function barAt(start: Progress) {
  let progress = start
  globalThis.fetch = async (url, init) => {
    if ((init?.method ?? 'GET') !== 'GET') return new Response(null, { status: 409 })
    if (url === '/api/continue-fresh-offer') return Response.json({ shown: true, percentage: 70 })
    assert.equal(url, '/api/sessions')
    const continue_fresh = {
      available: true,
      refusal: null,
      progress: progress && { can_cancel: false, reason: null, note_id: null, ...progress },
    }
    return Response.json([{ task_id: 7, usage: { context_percentage: 80 }, continue_fresh }])
  }

  function Host() {
    const { control, line } = module.useContinueFreshBar(7)
    return createElement(Fragment, null, control, line)
  }
  const container = new Node('div')
  const root = createRoot(container as unknown as Element)
  const client = new QueryClient()
  await act(async () =>
    root.render(createElement(QueryClientProvider, { client }, createElement(Host))),
  )
  await settle()

  const button = (label: string) =>
    container.find((n) => n.nodeName === 'BUTTON' && n.attributes['aria-label'] === label)
  return {
    button,
    alert: () => container.find((n) => n.attributes.role === 'alert')?.textContent,
    async press(label: string) {
      const target = button(label)
      assert.ok(target, `${label} is there to press`)
      const event = { type: 'click', target, bubbles: true, preventDefault() {} }
      await act(async () => {
        for (const capture of [true, false]) {
          for (const l of container.listeners) {
            if (l.type === 'click' && l.capture === capture) l.listener(event)
          }
        }
      })
      await settle()
    },
    /** Has Continue fresh go on by itself, and the page hear of it. */
    async moveOn(to: Progress) {
      progress = to
      await act(() => client.refetchQueries())
      await settle()
    },
    async leave() {
      await act(async () => root.unmount())
      client.clear()
    },
  }
}

const cancelled = { state: 'stopped', reason: { code: 'cancelled', message: 'Cancelled.' } }
const writing = { state: 'writing_handoff', can_cancel: true }
const notSent = {
  state: 'note_not_sent',
  reason: { code: 'not_sent', message: "The Note didn't get through." },
}
const CANCEL_REFUSED = 'DELETE /api/tasks/7/continue-fresh failed: 409'
const SEND_REFUSED = 'POST /api/tasks/7/continue-fresh/send-note failed: 409'

const PRESS_REFUSED = 'POST /api/tasks/7/continue-fresh failed: 409'

const cancel = ['Cancel', writing, 'Cancel Continue fresh', CANCEL_REFUSED] as const
const send = ['Send', notSent, 'Send the Continuation Note', SEND_REFUSED] as const
const press = ['press', null, 'Continue fresh', PRESS_REFUSED] as const

for (const [[what, start, label, message], how, end] of [
  [cancel, 'was cancelled', cancelled],
  [cancel, 'is offered again', null],
  [send, 'went well after all', { state: 'done' }],
  [send, 'is offered again', null],
] as const) {
  test(`a refused ${what} is no longer shown once Continue fresh ${how}`, async (t) => {
    const bar = await barAt(start)
    t.after(bar.leave)
    await bar.press(label)
    assert.equal(bar.alert(), message)

    await bar.moveOn(end)
    assert.ok(bar.button('Continue fresh'), 'Continue fresh is offered')
    assert.equal(bar.alert(), undefined)

    // Nor does it come back with the next one, as when that is pressed on another page.
    await bar.moveOn(start)
    assert.notEqual(bar.alert(), message)
  })
}

for (const [what, start, label, message] of [cancel, send, press]) {
  test(`a refused ${what} stays shown while what it was about goes on`, async (t) => {
    const bar = await barAt(start)
    t.after(bar.leave)
    await bar.press(label)

    await bar.moveOn(start)

    assert.equal(bar.alert(), message)
  })
}
