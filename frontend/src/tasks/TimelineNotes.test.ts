import assert from 'node:assert/strict'
import { test, type TestContext } from 'node:test'
import { fileURLToPath } from 'node:url'
import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { act, createElement, type ComponentType } from 'react'
import { runnerImport } from 'vite'
import type { Note } from './api.ts'

// The Timeline itself, rendered by React on a stand-in for the browser that has only what it needs
// of one. A press and a change call what React holds for the element.

class Node {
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
    this.childNodes = []
    if (text !== '') this.appendChild(new Node('#text', 3, text))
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
    page.activeElement = this
  }
  scrollIntoView() {}
  getBoundingClientRect() {
    return { top: 0, bottom: 0, height: 0 }
  }
  querySelectorAll() {
    return []
  }
  all(wanted: (node: Node) => boolean): Node[] {
    return [...(wanted(this) ? [this] : []), ...this.childNodes.flatMap((c) => c.all(wanted))]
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
  window: Object.assign(globalThis, {
    HTMLIFrameElement: class {},
    location: { pathname: '/', search: '', hash: '' },
    history: { state: null, replaceState() {}, pushState() {} },
    matchMedia: () => ({ matches: false, addEventListener() {}, removeEventListener() {} }),
    addEventListener() {},
    removeEventListener() {},
  }),
  document: page,
  IS_REACT_ACT_ENVIRONMENT: true,
  ResizeObserver: class {
    observe() {}
    disconnect() {}
  },
  getComputedStyle: () => ({ lineHeight: '24px', getPropertyValue: () => '0' }),
})

const { module } = await runnerImport<{ Timeline: ComponentType<Record<string, unknown>> }>(
  fileURLToPath(new URL('./Timeline.tsx', import.meta.url)),
  { configFile: false, logLevel: 'error' },
)
const { createRoot } = await import('react-dom/client')

const note = (id: number, more: Partial<Note> = {}): Note => ({
  id,
  task_id: 1,
  task_number: 1,
  author: 'user',
  text: `text of ${id}`,
  created_at: `2027-01-01T10:00:0${id % 10}Z`,
  edited_at: null,
  category: null,
  superseded: null,
  supersedes: [],
  ...more,
})

const by = (note_id: number | null, task_id = 1): Note['superseded'] => ({
  note_id,
  task_id,
  task_number: task_id,
  marked_by: 'user',
  marked_at: '2027-01-01T10:00:00Z',
})

type Sent = { method: string; url: string; body: Record<string, unknown> }

type Element = Node & Record<string, unknown>
const reactProps = (node: Node) => {
  const key = Object.keys(node).find((name) => name.startsWith('__reactProps'))!
  return (node as Element)[key] as Record<string, (event?: unknown) => void>
}

async function settle() {
  for (let i = 0; i < 3; i++) {
    await act(() => new Promise<void>((resolve) => setTimeout(resolve, 10)))
  }
}

/** Whether the element, and all it is in, shows. */
function shows(node: Node) {
  for (let at: Node | null = node; at; at = at.parentNode) {
    if ('hidden' in at.attributes) return false
  }
  return true
}

/**
 * A Task's timeline of these Notes. `sent` holds the changes asked for; `refuse` has the next one
 * refused with that message.
 */
async function openTimeline(t: TestContext, notes: Note[], props: Record<string, unknown> = {}) {
  const sent: Sent[] = []
  let refusal: string | null = null
  t.mock.method(globalThis, 'fetch', (url: string, init?: RequestInit) => {
    const method = init?.method ?? 'GET'
    if (method === 'GET') {
      if (url.endsWith('/by-number/99')) return Promise.resolve(Response.json({ id: 990 }))
      return Promise.resolve(Response.json(notes))
    }
    const body = JSON.parse(String(init!.body))
    sent.push({ method, url, body })
    if (refusal) {
      const message = refusal
      refusal = null
      return Promise.resolve(Response.json({ message }, { status: 409 }))
    }
    const id = Number(/notes\/(\d+)/.exec(url)?.[1])
    const found = notes.find((one) => one.id === id)
    if (url.endsWith('/mark')) {
      const superseded = body.current
        ? null
        : by(body.superseded_by_note_id ?? null, body.superseded_by_task_id ? 99 : 1)
      notes = notes.map((one) => (one === found ? { ...one, superseded } : one))
    }
    return Promise.resolve(Response.json(found ?? note(50)))
  })

  const container = page.body.appendChild(new Node('div'))
  const root = createRoot(container as unknown as globalThis.Element)
  const client = new QueryClient()
  t.after(async () => {
    await act(async () => root.unmount())
    client.clear()
    page.body.removeChild(container)
  })
  await act(async () =>
    root.render(
      createElement(
        QueryClientProvider,
        { client },
        createElement(module.Timeline, {
          taskId: 1,
          column: 'next',
          projectId: 1,
          issueNumber: null,
          issueUrl: null,
          ...props,
        }),
      ),
    ),
  )
  await settle()

  const named = (node: Node) => node.attributes['aria-label'] ?? node.textContent
  const buttons = (name: string) =>
    container.all((n) => n.nodeName === 'BUTTON' && named(n) === name && shows(n))
  const press = async (name: string, at = 0) => {
    const button = buttons(name)[at]
    assert.ok(button, `a button ${name}`)
    button.focus()
    await act(async () => {
      const props = reactProps(button)
      if (props.onClick) return props.onClick()
      const form = container.all((n) => n.nodeName === 'FORM' && n.contains(button))[0]
      reactProps(form).onSubmit({ preventDefault() {} })
    })
    await settle()
  }
  const fill = async (tag: 'INPUT' | 'SELECT' | 'TEXTAREA', value: string) => {
    const field = container.all((n) => n.nodeName === tag && n.attributes.type !== 'file')[0]
    await act(async () => reactProps(field).onChange({ target: { value } }))
    return field
  }
  return {
    sent,
    press,
    fill,
    buttons,
    refuse: (message: string) => (refusal = message),
    /** The text of each Note that shows, as read. */
    items: () =>
      container
        .all((n) => n.nodeName === 'LI' && shows(n))
        .map((li) => li.all((n) => n.nodeType === 3 && shows(n)).map((n) => n.nodeValue).join('')),
    alert: () => container.all((n) => n.attributes.role === 'alert')[0]?.textContent,
    focused: () => named(page.activeElement),
    fields: (tag: string) => container.all((n) => n.nodeName === tag && shows(n)),
  }
}

test('a current Note shows its number and Category, and a plain one no Category', async (t) => {
  const shown = await openTimeline(t, [note(2, { category: 'spec' }), note(3)])

  const [spec, plain] = shown.items()
  assert.match(spec, /Note 2, only in cdeck · Spec · /)
  assert.match(plain, /Note 3, only in cdeck · (?!Spec|Plain)\d/)
})

test('a Superseded Note is one line in its place, which a press opens', async (t) => {
  const shown = await openTimeline(t, [
    note(2, { category: 'spec', superseded: by(4) }),
    note(3, { superseded: by(null, 99) }),
    note(4, { category: 'spec' }),
  ])

  const [first, second, third] = shown.items()
  assert.equal(first, 'Note 2 · Spec · superseded byNote 4')
  assert.equal(second, 'Note 3 · superseded byT-99')
  assert.match(third, /text of 4/)

  const line = 'Note 2 · Spec · superseded by Note 4'
  await shown.press(line)
  assert.match(shown.items()[0], /text of 2.*Edit.*Mark current/)
  assert.equal(shown.focused(), line, 'the focus stays on what opened it')
  await shown.press(line)
  assert.equal(shown.items()[0], 'Note 2 · Spec · superseded byNote 4')
  assert.equal(shown.focused(), line)
})

test('the link of a Superseded Note goes to the Note that replaced it', async (t) => {
  const shown = await openTimeline(t, [
    note(2, { category: 'spec', superseded: by(4) }),
    note(4, { category: 'brief' }),
  ])
  await shown.press('Spec') // which leaves Note 4 out
  assert.equal(shown.items().length, 1)

  await shown.press('Note 4')

  assert.equal(shown.items().length, 2, 'the filter that hid it is dropped')
  assert.match(shown.focused(), /text of 4/)
})

test('with two or more Categories there are filters, and with fewer none', async (t) => {
  const one = await openTimeline(t, [note(2, { category: 'spec' }), note(3)])
  assert.equal(one.buttons('Spec').length, 0)

  const two = await openTimeline(t, [
    note(2, { category: 'spec' }),
    note(3),
    note(4, { category: 'brief' }),
  ])
  await two.press('Brief')
  assert.equal(two.items().length, 1)
  await two.press('Plain')
  assert.equal(two.items().length, 2)
  await two.press('Plain')
  await two.press('Brief')
  assert.equal(two.items().length, 3)
})

test('text about to be approved has no filters and shows Superseded Notes in full', async (t) => {
  const shown = await openTimeline(
    t,
    [note(2, { category: 'spec', superseded: by(4) }), note(4, { category: 'brief' })],
    { whole: true },
  )

  assert.equal(shown.buttons('Spec').length, 0)
  assert.match(shown.items()[0], /superseded byNote 4.*text of 2/)
})

test('a half-typed edit is not lost to a filter', async (t) => {
  const shown = await openTimeline(t, [
    note(2, { category: 'spec' }),
    note(4, { category: 'brief' }),
  ])
  await shown.press('Edit')
  const text = await shown.fill('TEXTAREA', 'half typed')

  await shown.press('Brief')

  assert.ok(shows(text))
  assert.equal(reactProps(text).value as unknown, 'half typed')
})

test('a new Note is plain by default, and may be given a Category', async (t) => {
  const shown = await openTimeline(t, [])
  await shown.press('Add a Note')
  await shown.fill('TEXTAREA', 'first')
  await shown.press('Add Note')
  assert.deepEqual(shown.sent.at(-1)!.body, { text: 'first' })

  await shown.press('Add a Note')
  const select = shown.fields('SELECT')[0]
  assert.deepEqual(
    select.childNodes.map((option) => option.textContent),
    ['Plain', 'Spec', 'Brief', 'Decision', 'Research', 'Report', 'Triage'],
  )
  await shown.fill('TEXTAREA', 'second')
  await shown.fill('SELECT', 'brief')
  await shown.press('Add Note')
  assert.deepEqual(shown.sent.at(-1)!.body, { text: 'second', category: 'brief' })
})

test('an edit sends the Category only where you changed it', async (t) => {
  const shown = await openTimeline(t, [note(2, { category: 'spec' })])
  await shown.press('Edit')
  await shown.press('Save Note')
  assert.deepEqual(shown.sent.at(-1)!.body, { text: 'text of 2', text_from: 'text of 2' })
  assert.equal(shown.focused(), 'Edit')

  await shown.press('Edit')
  await shown.fill('SELECT', 'plain')
  await shown.press('Save Note')
  assert.equal(shown.sent.at(-1)!.body.category, 'plain')
})

test("a Note with one of cdeck's Categories keeps it when edited", async (t) => {
  const shown = await openTimeline(t, [note(2, { category: 'continuation', author: 'agent' })])
  await shown.press('Edit')

  assert.equal(shown.fields('SELECT').length, 0)
  assert.match(shown.items()[0], /Category: Continuation, which only cdeck gives/)
  await shown.fill('TEXTAREA', 'changed')
  await shown.press('Save Note')
  assert.deepEqual(shown.sent.at(-1)!.body, { text: 'changed', text_from: 'text of 2' })
})

test('a Note is marked as Superseded by a Note, and marked current again', async (t) => {
  const shown = await openTimeline(t, [note(2), note(4)])
  await shown.press('Mark superseded')
  await shown.fill('INPUT', 'Note 4')
  await shown.press('Mark')

  assert.deepEqual(shown.sent.at(-1), {
    method: 'PATCH',
    url: '/api/notes/2/mark',
    body: { superseded_by_note_id: 4 },
  })
  assert.equal(shown.items()[0], 'Note 2 · superseded byNote 4')
  assert.equal(shown.focused(), 'Note 2 · superseded by Note 4')

  await shown.press('Note 2 · superseded by Note 4')
  await shown.press('Mark current')
  assert.deepEqual(shown.sent.at(-1)!.body, { current: true })
  assert.match(shown.items()[0], /text of 2/)
  assert.equal(shown.focused(), 'Mark superseded')
  assert.equal(shown.buttons('Mark current').length, 0)
})

test('a Note is marked as Superseded by a Task, named by its number', async (t) => {
  const shown = await openTimeline(t, [note(2)])
  await shown.press('Mark superseded')
  await shown.fill('INPUT', 'T-99')
  await shown.press('Mark')

  assert.deepEqual(shown.sent.at(-1)!.body, { superseded_by_task_id: 990 })
  assert.equal(shown.items()[0], 'Note 2 · superseded byT-99')
})

test('a refused mark says why and keeps what was typed', async (t) => {
  const shown = await openTimeline(t, [note(2)])
  await shown.press('Mark superseded')
  await shown.fill('INPUT', 'the new one')
  await shown.press('Mark')
  assert.match(shown.alert()!, /such as 245/)
  assert.equal(shown.sent.length, 0)

  shown.refuse("A Note can't supersede itself.")
  const input = await shown.fill('INPUT', '2')
  await shown.press('Mark')

  assert.equal(shown.alert(), "Could not mark the Note: A Note can't supersede itself.")
  assert.equal(reactProps(input).value as unknown, '2')
  await shown.press('Cancel')
  assert.equal(shown.focused(), 'Mark superseded')
})
