import assert from 'node:assert/strict'
import { after, test } from 'node:test'
import { fileURLToPath } from 'node:url'
import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { act, createElement, Fragment, type ReactNode } from 'react'
import { runnerImport } from 'vite'

// Continue fresh in the bar and in the Task panel, rendered by React on a stand-in for the browser
// that has only what they need of it, with cdeck's answers as the test sets them.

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
type Panel = { ContinueFresh(props: { taskId: number }): ReactNode }
const load = async <T>(file: string) =>
  (
    await runnerImport<T>(fileURLToPath(new URL(file, import.meta.url)), {
      configFile: false,
      logLevel: 'error',
    })
  ).module
const barModule = await load<Bar>('./ContinueFreshBar.tsx')
const panelModule = await load<Panel>('./ContinueFresh.tsx')
// Only now, as it looks for a window when it loads.
const { createRoot } = await import('react-dom/client')

const realFetch = globalThis.fetch
after(() => {
  globalThis.fetch = realFetch
})

type Progress = {
  state: string
  can_cancel?: boolean
  reason?: object | null
  /** When this one was pressed, which stays the same until it ends. */
  pressed_at?: string
} | null

/** What cdeck says of one Task's live Session. */
type Live = { progress: Progress; context?: number; ended?: boolean }

function Bar({ taskId }: { taskId: number }) {
  const { control, line } = barModule.useContinueFreshBar(taskId)
  return createElement(Fragment, null, control, line)
}

/** Where Continue fresh shows, with what its buttons are called there. */
const inBar = {
  where: 'in the bar',
  View: Bar,
  PRESS: 'Continue fresh',
  CANCEL: 'Cancel Continue fresh',
}
const inPanel = {
  where: 'in the Task panel',
  View: panelModule.ContinueFresh,
  PRESS: 'Continue fresh',
  CANCEL: 'Cancel',
}
const SEND = 'Send the Continuation Note'

/**
 * Continue fresh for Task 7, whose Context is full, on which every press is refused with a bare
 * 409. Task 8 has a Session too, with none under way unless `other` says so, and its presses are
 * refused in the same way unless they are `accepted`.
 */
async function shownAt(
  View: (props: { taskId: number }) => ReactNode,
  start: Progress,
  { other = null, accepted = false }: { other?: Progress; accepted?: boolean } = {},
) {
  let live: Live = { progress: start }
  let listed = true
  let answered: Promise<void> = Promise.resolve()
  const sessionOf = (task_id: number, { progress, context = 80 }: Live) => ({
    task_id,
    usage: { context_percentage: context },
    continue_fresh: {
      available: true,
      refusal: null,
      progress: progress && {
        can_cancel: false,
        reason: null,
        note_id: null,
        pressed_at: '2027-01-01T10:00:00Z',
        ...progress,
      },
    },
  })
  globalThis.fetch = async (url, init) => {
    if ((init?.method ?? 'GET') !== 'GET') {
      await answered
      const goesWell = accepted && String(url).startsWith('/api/tasks/8/')
      return new Response(null, { status: goesWell ? 204 : 409 })
    }
    if (url === '/api/continue-fresh-offer') return Response.json({ shown: true, percentage: 70 })
    assert.equal(url, '/api/sessions')
    if (!listed) return new Response(null, { status: 500 })
    const sessions = live.ended ? [] : [sessionOf(7, live)]
    return Response.json([...sessions, sessionOf(8, { progress: other })])
  }

  const container = new Node('div')
  const root = createRoot(container as unknown as Element)
  const client = new QueryClient()
  const show = async (taskId: number) => {
    await act(async () =>
      root.render(
        createElement(QueryClientProvider, { client }, createElement(View, { taskId })),
      ),
    )
    await settle()
  }
  await show(7)

  const button = (label: string) =>
    container.find(
      (n) =>
        n.nodeName === 'BUTTON' &&
        (n.attributes['aria-label'] === label || n.textContent === label),
    )
  const refetch = async () => {
    await act(() => client.refetchQueries())
    await settle()
  }
  return {
    button,
    show,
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
    async moveOn(to: Progress, rest: Omit<Live, 'progress'> = {}) {
      live = { progress: to, ...rest }
      await refetch()
    },
    /** Has the next press wait for its refusal until the returned function is called. */
    holdAnswer() {
      let answer = () => {}
      answered = new Promise((resolve) => (answer = resolve))
      return async () => {
        answer()
        await settle()
      }
    },
    /** Has the list of Sessions fail to be read, or be read again. */
    async list(readable: boolean) {
      listed = readable
      await refetch()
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

for (const { where, View, PRESS, CANCEL } of [inBar, inPanel]) {
  const cancel = ['Cancel', writing, CANCEL, CANCEL_REFUSED] as const
  const send = ['Send', notSent, SEND, SEND_REFUSED] as const
  const press = ['press', null, PRESS, PRESS_REFUSED] as const

  for (const [[what, start, label, message], how, end] of [
    [cancel, 'was cancelled', cancelled],
    [cancel, 'is offered again', null],
    [send, 'went well after all', { state: 'done' }],
    [send, 'is offered again', null],
  ] as const) {
    test(`${where}, a refused ${what} goes once Continue fresh ${how}`, async (t) => {
      const shown = await shownAt(View, start)
      t.after(shown.leave)
      await shown.press(label)
      assert.equal(shown.alert(), message)

      await shown.moveOn(end)
      assert.ok(shown.button(PRESS), 'Continue fresh is offered')
      assert.equal(shown.alert(), undefined)

      // Nor does it come back with the next one, as when that is pressed on another page.
      await shown.moveOn(start)
      assert.notEqual(shown.alert(), message)
    })
  }

  for (const [what, start, label, message] of [cancel, send]) {
    for (const [how, end, rest] of [
      ['with Context below the offer', cancelled, { context: 10 }],
      ['with the Session', null, { ended: true }],
    ] as const) {
      test(`${where}, a refused ${what} that ended ${how} doesn't come back`, async (t) => {
        const shown = await shownAt(View, start)
        t.after(shown.leave)
        await shown.press(label)

        await shown.moveOn(end, rest)
        await shown.moveOn(start)

        assert.notEqual(shown.alert(), message)
      })
    }

    test(`${where}, a refused ${what} outlasts a list of Sessions that can't be read`, async (t) => {
      const shown = await shownAt(View, start)
      t.after(shown.leave)
      await shown.press(label)

      await shown.list(false)
      await shown.list(true)

      assert.equal(shown.alert(), message)
    })
  }

  for (const [what, start, label, message] of [cancel, send, press]) {
    test(`${where}, a refused ${what} stays while what it was about goes on`, async (t) => {
      const shown = await shownAt(View, start)
      t.after(shown.leave)
      await shown.press(label)

      await shown.moveOn(start)

      assert.equal(shown.alert(), message)
    })
  }

  for (const [how, end] of [
    ['was cancelled', cancelled],
    ['is done', { state: 'done' }],
    ['is offered again', null],
  ] as const) {
    test(`${where}, a refused press goes once one from another page ${how}`, async (t) => {
      const shown = await shownAt(View, null)
      t.after(shown.leave)
      await shown.press(PRESS)
      assert.equal(shown.alert(), PRESS_REFUSED)

      await shown.moveOn(writing)
      await shown.moveOn(end)

      assert.ok(shown.button(PRESS), 'Continue fresh is offered')
      assert.equal(shown.alert(), undefined)
    })
  }

  for (const [how, earlier] of [
    ['was cancelled', cancelled],
    ['is done', { state: 'done' }],
  ] as const) {
    test(`${where}, a refused press stays where an earlier one ${how}`, async (t) => {
      const shown = await shownAt(View, earlier)
      t.after(shown.leave)
      await shown.press(PRESS)

      // Something else of the Session changes, so that the page draws it anew.
      await shown.moveOn(earlier, { context: 90 })

      assert.equal(shown.alert(), PRESS_REFUSED)
    })
  }

  test(`${where}, a refused press goes once one started while Sessions couldn't be read`, async (t) => {
    const shown = await shownAt(View, null)
    t.after(shown.leave)
    await shown.press(PRESS)

    await shown.list(false)
    await shown.list(true)
    assert.equal(shown.alert(), PRESS_REFUSED)

    await shown.list(false)
    await shown.moveOn(writing)
    await shown.list(true)
    assert.equal(shown.alert(), undefined)
  })

  test(`${where}, a refused Cancel stays once Continue fresh can't be cancelled`, async (t) => {
    const shown = await shownAt(View, writing)
    t.after(shown.leave)
    await shown.press(CANCEL)

    await shown.moveOn({ state: 'clearing' })

    assert.equal(shown.alert(), CANCEL_REFUSED)
  })

  test(`${where}, a refused press goes once the next Continue fresh has started`, async (t) => {
    const shown = await shownAt(View, null)
    t.after(shown.leave)
    await shown.press(PRESS)
    assert.equal(shown.alert(), PRESS_REFUSED)

    // Started and cancelled on another page.
    await shown.moveOn(writing)
    assert.ok(shown.button(CANCEL), 'the next one is under way')
    const whileUnderWay = shown.alert()
    await shown.moveOn(cancelled)
    assert.ok(shown.button(PRESS), 'Continue fresh is offered')
    const onceCancelled = shown.alert()

    assert.deepEqual(
      { whileUnderWay, onceCancelled },
      { whileUnderWay: undefined, onceCancelled: undefined },
    )
  })

  // cdeck lists one as under way while it types the prompt, and refuses the press if that fails.
  test(`${where}, a refused press stays though it was listed as under way itself`, async (t) => {
    const shown = await shownAt(View, null)
    t.after(shown.leave)
    const answer = shown.holdAnswer()
    await shown.press(PRESS)
    await shown.moveOn(writing)

    await answer()
    assert.equal(shown.alert(), PRESS_REFUSED)
    await shown.moveOn(null)

    assert.equal(shown.alert(), PRESS_REFUSED)
  })
}

for (const { where, View, PRESS } of [inBar, inPanel]) {
  test(`${where}, a refused press outlasts a list of Sessions that can't be read`, async (t) => {
    const shown = await shownAt(View, null)
    t.after(shown.leave)
    const answer = shown.holdAnswer()
    await shown.press(PRESS)
    // Its own, still listed as the refusal arrives.
    await shown.moveOn(writing)
    await answer()

    await shown.list(false)
    await shown.list(true)

    assert.equal(shown.alert(), PRESS_REFUSED)
  })

  test(`${where}, a second refused press stays though it was listed as under way`, async (t) => {
    const shown = await shownAt(View, null)
    t.after(shown.leave)
    await shown.press(PRESS)
    // Past the double tap, which the bar takes for nothing.
    await new Promise((resolve) => setTimeout(resolve, 500))
    const answer = shown.holdAnswer()
    await shown.press(PRESS)
    await shown.moveOn(writing)

    await answer()

    assert.equal(shown.alert(), PRESS_REFUSED)
  })
}

const LATER = { pressed_at: '2027-01-01T10:05:00Z' }

for (const { where, View, PRESS } of [inBar, inPanel]) {
  for (const [after, start] of [
    ['the first', null],
    ['one after a cancelled one', cancelled],
  ] as const) {
    test(`${where}, a refused press goes once another, ${after}, ran while the Sessions couldn't be read`, async (t) => {
      const shown = await shownAt(View, start)
      t.after(shown.leave)
      await shown.press(PRESS)
      assert.equal(shown.alert(), PRESS_REFUSED)

      // Started and cancelled on another page, unseen by this one.
      await shown.list(false)
      await shown.moveOn({ ...writing, ...LATER })
      await shown.moveOn({ ...cancelled, ...LATER })
      await shown.list(true)

      assert.ok(shown.button(PRESS), 'Continue fresh is offered')
      assert.equal(shown.alert(), undefined)
    })

    test(`${where}, a press refused only after another, ${after}, has ended isn't left on show`, async (t) => {
      const shown = await shownAt(View, start)
      t.after(shown.leave)
      const answer = shown.holdAnswer()
      await shown.press(PRESS)
      await shown.moveOn({ ...writing, ...LATER })
      await shown.moveOn({ ...cancelled, ...LATER })

      await answer()

      assert.ok(shown.button(PRESS), 'Continue fresh is offered')
      assert.equal(shown.alert(), undefined)
    })
  }

  test(`${where}, a refused press stays while only the one before it is listed`, async (t) => {
    const shown = await shownAt(View, cancelled)
    t.after(shown.leave)
    await shown.press(PRESS)

    await shown.list(false)
    await shown.list(true)

    assert.equal(shown.alert(), PRESS_REFUSED)
  })

  // A press is listed in place of the one before it, and no longer once typing its prompt has failed.
  test(`${where}, a refused press stays once neither it nor the one before it is listed`, async (t) => {
    const shown = await shownAt(View, cancelled)
    t.after(shown.leave)
    const answer = shown.holdAnswer()
    await shown.press(PRESS)
    await shown.moveOn({ ...writing, ...LATER })

    await answer()
    assert.equal(shown.alert(), PRESS_REFUSED)
    await shown.moveOn(null)

    assert.equal(shown.alert(), PRESS_REFUSED)
  })

  test(`${where}, a second refused press stays while the one that dropped the first is listed`, async (t) => {
    const shown = await shownAt(View, null)
    t.after(shown.leave)
    await shown.press(PRESS)
    await shown.moveOn({ ...cancelled, ...LATER })
    assert.equal(shown.alert(), undefined)
    // Past the double tap, which the bar takes for nothing.
    await new Promise((resolve) => setTimeout(resolve, 500))

    await shown.press(PRESS)
    await shown.list(false)
    await shown.list(true)

    assert.equal(shown.alert(), PRESS_REFUSED)
  })
}

// Only the bar is switched from Task to Task: the panel is keyed by its Task.
for (const [what, start, label, message] of [
  ['Cancel', writing, inBar.CANCEL, CANCEL_REFUSED],
  ['Send', notSent, SEND, SEND_REFUSED],
] as const) {
  test(`a refused ${what} is kept for its Task while the bar shows another`, async (t) => {
    const bar = await shownAt(Bar, start)
    t.after(bar.leave)
    await bar.press(label)

    await bar.show(8)
    assert.equal(bar.alert(), undefined)
    await bar.show(7)

    assert.equal(bar.alert(), message)
  })

  test(`a refused ${what} that ended while the bar showed another Task is gone`, async (t) => {
    const bar = await shownAt(Bar, start)
    t.after(bar.leave)
    await bar.press(label)
    await bar.show(8)

    await bar.moveOn(cancelled)
    await bar.moveOn(start)
    await bar.show(7)

    assert.notEqual(bar.alert(), message)
  })
}

test('a refused press whose other one ended while the bar showed another Task is gone', async (t) => {
  const bar = await shownAt(Bar, null)
  t.after(bar.leave)
  await bar.press(inBar.PRESS)
  await bar.show(8)

  await bar.moveOn(writing)
  await bar.moveOn(cancelled)
  await bar.show(7)

  assert.notEqual(bar.alert(), PRESS_REFUSED)
})

test('a refused press is gone if the next started while the bar showed another Task', async (t) => {
  const bar = await shownAt(Bar, null)
  t.after(bar.leave)
  await bar.press(inBar.PRESS)
  assert.equal(bar.alert(), PRESS_REFUSED)
  await bar.show(8)

  await bar.moveOn(writing)
  await bar.show(7)

  assert.equal(bar.alert(), undefined)
})

for (const [how, accepted, message] of [
  ['that goes well', true, undefined],
  ['that is refused too', false, 'DELETE /api/tasks/8/continue-fresh failed: 409'],
] as const) {
  test(`a refused press isn't shown under another Task after a Cancel there ${how}`, async (t) => {
    const bar = await shownAt(Bar, null, { other: writing, accepted })
    t.after(bar.leave)
    await bar.press(inBar.PRESS)
    assert.equal(bar.alert(), PRESS_REFUSED)
    await bar.show(8)
    assert.equal(bar.alert(), undefined)
    // Longer than what is taken for the second tap of a double tap.
    await new Promise((resolve) => setTimeout(resolve, 600))

    await bar.press(inBar.CANCEL)

    assert.equal(bar.alert(), message)
  })
}

test('a Cancel keeps what the press before it on the same Task was refused for', async (t) => {
  const bar = await shownAt(Bar, null)
  t.after(bar.leave)
  const answer = bar.holdAnswer()
  // cdeck lists a press as under way while it types the prompt, and can still refuse it then.
  await bar.press(inBar.PRESS)
  await bar.moveOn(writing)
  await answer()
  assert.equal(bar.alert(), PRESS_REFUSED)
  await new Promise((resolve) => setTimeout(resolve, 600))

  await bar.press(inBar.CANCEL)

  assert.equal(bar.alert(), PRESS_REFUSED)
})
