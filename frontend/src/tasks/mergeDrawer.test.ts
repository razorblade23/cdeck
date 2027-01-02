import assert from 'node:assert/strict'
import { test, type TestContext } from 'node:test'
import { fileURLToPath } from 'node:url'
import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { act, createElement, type ComponentType } from 'react'
import { runnerImport } from 'vite'

// A Task's Pull request section and its Merge drawer, rendered by React on a stand-in for the
// browser (as in ContinueFreshFocus.test.ts): what the drawer shows as it opens and as it is read
// again, and where the press of Merge leaves the keyboard focus.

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

/** Types into a field: its value changes, and React's `onChange` for it is told. */
async function type(field: Node, value: string) {
  field.value = value
  // React keeps an element's props on it, under a name it makes up.
  const key = Object.keys(field).find((name) => name.startsWith('__reactProps'))!
  const props = (field as unknown as Record<string, { onChange: (e: object) => void }>)[key]
  await act(async () => props.onChange({ target: field }))
  await settle()
}

async function tellAll(target: Node, name: string) {
  const event = { type: name, target, bubbles: true, preventDefault() {}, stopPropagation() {} }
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

/** Lets answers arrive and React draw them; then the browser takes the focus off what is disabled. */
async function settle() {
  await act(() => new Promise<void>((resolve) => setTimeout(resolve, 20)))
  if (page.activeElement.disabled) page.activeElement = page.body
}

/** Enter on what has the focus, which a browser makes a click of unless it is disabled. */
async function press(target: Node) {
  target.focus()
  if (!target.disabled) await tellAll(target, 'click')
}

Object.assign(globalThis, {
  history: { state: null, pushState() {}, replaceState() {}, back() {}, go() {} },
  location: { pathname: '/', search: '', hash: '' },
  addEventListener() {},
  removeEventListener() {},
  matchMedia: () => ({ matches: false, addEventListener() {}, removeEventListener() {} }),
})

const streams: FakeStream[] = []
class FakeStream {
  static CLOSED = 2
  readyState = 1
  onopen: (() => void) | null = null
  onmessage: (() => void) | null = null
  onerror: (() => void) | null = null
  constructor() {
    streams.push(this)
  }
  close() {}
}
Object.assign(globalThis, { EventSource: FakeStream })
// What the Task panel looks for as well.
class FakeObserver {
  observe() {}
  disconnect() {}
}
Object.assign(globalThis, { ResizeObserver: FakeObserver, HTMLElement: Node })

const load = async <T>(path: string) =>
  (
    await runnerImport<T>(fileURLToPath(new URL(path, import.meta.url)), {
      configFile: false,
      logLevel: 'error',
    })
  ).module
const { section, panel, live, api } = await (async () => {
  const section = await load<{
    PullRequestSection: ComponentType<{
      taskId: number
      hasBranch: boolean
      unfinishedRun: boolean
    }>
  }>('./PullRequestSection.tsx')
  const panel = await load<{ TaskPanel: ComponentType<Record<string, unknown>> }>('./TaskPanel.tsx')
  const live = await load<{ useLiveUpdates: () => void }>('../api/useLiveUpdates.ts')
  const api = await load<{
    useUpdateTask: (taskId: number) => { mutateAsync: (body: object) => Promise<unknown> }
  }>('./api.ts')
  return { section, panel, live, api }
})()
// Only now, as it looks for a window when it loads.
const { createRoot } = await import('react-dom/client')

const assessment = (changes: Record<string, unknown> = {}) => ({
  available: true,
  title: 'The title',
  body: 'The body',
  head: 'abc',
  pull_request_url: null,
  pull_request_draft: null,
  merged_url: null,
  checks: null,
  checks_unread: false,
  methods: ['merge'],
  default_method: 'merge',
  findings: [],
  refusal: null,
  local: false,
  target_branch: null,
  pushes: false,
  remote_host: null,
  resolve: null,
  resolution_tested: null,
  readiness: null,
  waits_for_checks: false,
  ...changes,
})

const progress = (changes: Record<string, unknown> = {}) => ({
  state: 'none',
  seconds: 0,
  waiting_seconds: null,
  mode: null,
  draft: false,
  target_branch: null,
  pushes: false,
  reason: null,
  message: null,
  result: null,
  ...changes,
})

const task = (changes: Record<string, unknown> = {}) => ({
  id: 1,
  number: 1,
  project_id: 1,
  title: 'The title',
  body: '',
  column: 'next',
  agent: 'claude',
  position: 0,
  ancestors: [],
  ancestor_ids: [],
  ancestor_numbers: [],
  freed_by_wontfix: [],
  freed_by_wontfix_numbers: [],
  children: [],
  blocked_child_ids: [],
  blocked_child_numbers: [],
  blocked_by: [],
  blocks: [],
  blocked: false,
  labels: [],
  areas: [],
  handoff_note: null,
  created_at: '2026-01-01T00:00:00Z',
  updated_at: '2026-01-01T00:00:00Z',
  session_state: null,
  issue_number: null,
  issue_url: null,
  issue_author: null,
  parent_id: null,
  has_session: false,
  has_unfinished_run: false,
  worktree_path: '/worktrees/one',
  worktree_branch: 'task-1',
  worktree_unfinished: false,
  ...changes,
})

/** A Task's section, or its whole panel, with its server, whose answers the test sets. */
async function open(t: TestContext, where: 'section' | 'panel' = 'section') {
  const server = {
    title: 'The title',
    task: task(),
    assessment: () => Promise.resolve(Response.json(assessment())),
    progress: progress(),
    branch: true,
    merge: () => Promise.resolve(Response.json(progress({ state: 'working' }), { status: 202 })),
  }
  const asked = { assessment: 0 }
  const presses: Record<string, unknown>[] = []
  const posted: string[] = []
  t.mock.method(globalThis, 'fetch', (url: string, init?: RequestInit) => {
    if (init?.method === 'PATCH') return Promise.resolve(Response.json(server.task))
    if (init?.method === 'POST') {
      posted.push(url)
      presses.push(JSON.parse(String(init.body)))
      const answer = server.merge()
      return answer
    }
    if (url === '/api/tasks/1/merge') {
      asked.assessment += 1
      return server.assessment()
    }
    if (url === '/api/tasks/1/merge/progress') {
      return Promise.resolve(Response.json(server.progress))
    }
    if (url !== '/api/tasks/1/pull-request') {
      return Promise.resolve(Response.json(url === '/api/sessions' ? [] : null))
    }
    return Promise.resolve(
      Response.json({
        available: true,
        url: null,
        disabled_reason: server.branch ? null : 'This Task has no Worktree branch.',
        warning: null,
        title: server.title,
        body: 'The body',
      }),
    )
  })

  // How far the clock has been moved on, as the live updates time their reads by it.
  let later = 0
  const now = Date.now
  t.mock.method(Date, 'now', () => now() + later)

  const container = page.body.appendChild(new Node('div'))
  const root = createRoot(container as unknown as Element)
  const client = new QueryClient()
  t.after(async () => {
    await act(async () => root.unmount())
    client.clear()
    page.body.removeChild(container)
  })
  let update: ReturnType<typeof api.useUpdateTask>
  function App() {
    live.useLiveUpdates()
    update = api.useUpdateTask(1)
    if (where === 'panel') {
      return createElement(panel.TaskPanel, {
        task: server.task,
        loadingAnother: false,
        openFailure: null,
        onClose() {},
        onDeleted() {},
        opening: { pending: null, onOpenSession() {} },
        moving: { pending: false, onMove() {} },
        noteDrafts: { get: () => undefined, set() {}, subscribe: () => () => {} },
        reportUnsaved() {},
        onOpenTask() {},
      })
    }
    return createElement(section.PullRequestSection, {
      taskId: 1,
      hasBranch: true,
      unfinishedRun: false,
    })
  }
  const render = async () => {
    await act(async () =>
      root.render(createElement(QueryClientProvider, { client }, createElement(App))),
    )
    await settle()
  }
  await render()

  const find = (name: string, text?: string) =>
    container.find((n) => n.nodeName === name && (text === undefined || n.textContent === text))
  const dialog = () => find('DIALOG')
  return {
    server,
    asked,
    presses,
    posted,
    client,
    render,
    find,
    dialog,
    text: () => container.textContent,
    merge: () => dialog()?.find((n) => n.nodeName === 'BUTTON' && /^Merg/.test(n.textContent)),
    async openDrawer() {
      await press(find('BUTTON', 'Merge')!)
      assert.ok(dialog(), 'the drawer is open')
    },
    /** The server says that something changed, long enough after the last time to be read at once. */
    async told(next: ReturnType<typeof progress>) {
      server.progress = next
      later += 1_000
      await act(async () => streams.at(-1)!.onmessage!())
      await settle()
    },
    async edit(changes: Record<string, unknown>) {
      await act(async () => void (await update.mutateAsync(changes)))
      await settle()
    },
    async rereadQuietly() {
      // Not awaited: the read may be held.
      await act(async () => void client.invalidateQueries({ queryKey: ['merge-assessment', 1] }))
      await settle()
    },
  }
}

const disabled = (button: Node) => button.disabled || button.attributes['aria-disabled'] === 'true'

const held = () => {
  let answer = (_response: Response) => {}
  const response = new Promise<Response>((resolve) => (answer = resolve))
  return { response: () => response, answer: (r: Response) => answer(r) }
}

test('with a read at most a minute old the drawer opens complete, with Merge enabled', async (t) => {
  t.mock.timers.enable({ apis: ['Date'], now: 1_000_000 })
  const shown = await open(t)
  assert.equal(shown.asked.assessment, 1, 'read ahead')
  t.mock.timers.tick(59_000)
  shown.server.assessment = held().response

  await shown.openDrawer()

  assert.equal(shown.asked.assessment, 1)
  assert.equal(disabled(shown.merge()!), false)
})

test('an older read is shown, and Merge waits for it to be read again', async (t) => {
  t.mock.timers.enable({ apis: ['Date'], now: 1_000_000 })
  const shown = await open(t)
  t.mock.timers.tick(61_000)
  const again = held()
  shown.server.assessment = again.response

  await shown.openDrawer()

  assert.ok(shown.find('INPUT'), 'shown')
  assert.equal(disabled(shown.merge()!), true)
  await press(shown.merge()!)
  assert.equal(shown.presses.length, 0)

  again.answer(Response.json(assessment({ head: 'def' })))
  await settle()

  assert.equal(disabled(shown.merge()!), false)
  assert.match(shown.text(), /The branch has changed since you opened this/)
})

test('with nothing read yet there is no Merge, only the loading line', async (t) => {
  t.mock.method(QueryClient.prototype, 'prefetchQuery', () => Promise.resolve())
  const shown = await open(t)
  shown.server.assessment = held().response

  await shown.openDrawer()

  assert.match(shown.text(), /Looking at the branch and asking GitHub…/)
  assert.equal(shown.merge(), undefined)
})

test('a live update does not read the assessment again', async (t) => {
  const shown = await open(t)
  await shown.openDrawer()

  await act(async () => streams.at(-1)!.onmessage!())
  await settle()

  assert.equal(shown.asked.assessment, 1)
})

test('a quiet re-read leaves the button, the focus and what was typed alone', async (t) => {
  const shown = await open(t)
  await shown.openDrawer()
  await type(shown.find('INPUT')!, 'My own title')
  const merge = shown.merge()!
  merge.focus()
  const again = held()
  shown.server.assessment = again.response

  await shown.rereadQuietly()

  assert.equal(disabled(merge), false)
  assert.ok(page.activeElement === merge)
  assert.doesNotMatch(shown.text(), /Looking at the branch again/)
  again.answer(Response.json(assessment({ title: 'Another', head: 'def' })))
  await settle()
  assert.equal(shown.find('INPUT')!.value, 'My own title')
  assert.ok(page.activeElement === merge)
  assert.match(shown.text(), /The branch has changed since you opened this/)
})

test('a quiet re-read that fails keeps what is shown, and says so', async (t) => {
  const shown = await open(t)
  await shown.openDrawer()
  shown.server.assessment = () => Promise.resolve(new Response(null, { status: 502 }))

  await shown.rereadQuietly()

  assert.ok(shown.find('INPUT'))
  assert.match(shown.text(), /couldn't be refreshed/)
  assert.equal(disabled(shown.merge()!), false)
})

test('a refusal that makes the read stale makes Merge wait for the re-read', async (t) => {
  const shown = await open(t)
  await shown.openDrawer()
  shown.server.merge = () =>
    Promise.resolve(
      Response.json({ reason: 'branch_moved', message: 'It moved.' }, { status: 409 }),
    )
  shown.server.assessment = held().response

  await press(shown.merge()!)

  assert.match(shown.text(), /It moved\./)
  assert.equal(disabled(shown.merge()!), true)
})

test('a press closes the drawer, and the section tells how the merge goes', async (t) => {
  const shown = await open(t)
  await shown.openDrawer()
  shown.server.progress = progress({ state: 'working', mode: 'merge-new' })

  await press(shown.merge()!)

  assert.equal(shown.dialog(), undefined)
  assert.deepEqual(shown.presses[0].expected_head, 'abc')
  const button = shown.find('BUTTON', 'Merging…')!
  assert.equal(disabled(button), true)
  assert.match(shown.text(), /Pushing the branch, opening the Pull request/)
  assert.equal(page.activeElement.attributes.role, 'status', 'the focus is on the line')
  const line = page.activeElement

  await shown.told(progress({ state: 'failed', message: 'GitHub said no.' }))

  assert.match(shown.text(), /GitHub said no\./)
  assert.equal(disabled(shown.find('BUTTON', 'Merge')!), false)
  assert.ok(page.activeElement === line)

  shown.server.branch = false
  await shown.told(
    progress({
      state: 'merged',
      result: {
        url: null,
        head: 'abc',
        method: 'merge',
        merge_commit: 'fed',
        target_branch: 'trunk',
        pushed: false,
        finished: true,
        note: null,
      },
    }),
  )

  assert.match(shown.text(), /The branch is merged into trunk\./)
  assert.match(shown.text(), /The Task is done\./)
  assert.ok(page.activeElement === line)
})

test('after a reload the section shows a merge still working', async (t) => {
  t.mock.method(QueryClient.prototype, 'prefetchQuery', () => Promise.resolve())
  const shown = await open(t)

  await shown.told(progress({ state: 'working', mode: 'finish' }))

  assert.equal(disabled(shown.find('BUTTON', 'Finishing…')!), true)
  assert.match(shown.text(), /Finishing the Task…/)
})

for (const [after, how] of [
  ['a refusal', 'refuse'],
  ['a press made elsewhere', 'elsewhere'],
] as const) {
  test(`the read kept is thrown away after ${after}`, async (t) => {
    const shown = await open(t)
    if (how === 'refuse') {
      await shown.openDrawer()
      shown.server.merge = () =>
        Promise.resolve(
          Response.json({ reason: 'merge_in_progress', message: 'Wait.' }, { status: 409 }),
        )
      await press(shown.merge()!)
      shown.server.assessment = held().response // read ahead again as the drawer closes
      await press(shown.find('BUTTON', 'Cancel')!)
    } else {
      await shown.told(progress({ state: 'working' }))
      shown.server.assessment = held().response
      await shown.told(progress({ state: 'failed', message: 'No.' }))
    }

    await shown.openDrawer()

    assert.match(shown.text(), /Looking at the branch and asking GitHub…/)
  })
}

const mergedResult = progress({
  state: 'merged',
  result: {
    url: 'https://github.com/o/r/pull/9',
    head: 'abc',
    method: 'merge',
    merge_commit: 'fed',
    target_branch: null,
    pushed: false,
    finished: true,
    note: null,
  },
})
const withoutWorktree = { column: 'done', worktree_path: null, worktree_branch: null }

test('the Task panel tells the result once the Worktree is gone, and keeps the focus', async (t) => {
  const shown = await open(t, 'panel')
  await shown.openDrawer()
  shown.server.progress = progress({ state: 'working', mode: 'merge-new' })
  await press(shown.merge()!)
  const line = page.activeElement
  assert.equal(line.attributes.role, 'status')

  shown.server.branch = false
  shown.server.task = task(withoutWorktree)
  await shown.told(mergedResult)
  await shown.render()

  assert.match(shown.text(), /The Pull request is merged\./)
  assert.ok(page.activeElement === line, 'the focus is still on the line')
  assert.ok(shown.find('A', 'Pull request'))
  assert.equal(shown.find('BUTTON', 'Merge'), undefined)
})

for (const [where, becomes] of [
  ['panel', 'gone'],
  ['section', 'disabled'],
] as const) {
  test(`closing the drawer after a merge made elsewhere focuses its result, the button ${becomes}`, async (t) => {
    const shown = await open(t, where)
    await shown.openDrawer()
    const focused = page.activeElement
    shown.server.branch = false
    shown.server.task = task(withoutWorktree)
    await shown.told(mergedResult)
    await shown.render()
    assert.ok(shown.dialog(), 'the drawer stays open')
    assert.ok(page.activeElement === focused, 'the focus does not move while it is open')

    await press(shown.dialog()!.find((n) => n.textContent === 'Cancel')!)

    assert.equal(shown.dialog(), undefined)
    assert.equal(shown.find('BUTTON', 'Merge')?.disabled, becomes === 'gone' ? undefined : true)
    const { nodeName, attributes, textContent } = page.activeElement
    assert.notEqual(nodeName, 'BODY', 'the focus is not dropped to the body')
    assert.equal(attributes.role, 'status')
    assert.match(textContent, /The Pull request is merged\./)
  })
}

test('closing the drawer after a merge that failed elsewhere focuses the button', async (t) => {
  const shown = await open(t)
  await shown.openDrawer()
  await shown.told(progress({ state: 'failed', message: 'GitHub said no.' }))

  await press(shown.find('BUTTON', 'Cancel')!)

  assert.equal(shown.dialog(), undefined)
  assert.ok(page.activeElement === shown.find('BUTTON', 'Merge'))
})

test('closing the drawer while a merge made elsewhere runs focuses the busy button', async (t) => {
  const shown = await open(t)
  await shown.openDrawer()
  await shown.told(progress({ state: 'working', mode: 'merge-new' }))

  await press(shown.find('BUTTON', 'Cancel')!)

  assert.equal(shown.dialog(), undefined)
  assert.equal(page.activeElement.nodeName, 'BUTTON')
  assert.equal(page.activeElement.attributes['aria-disabled'], 'true')
})

test('the Task panel tells the result after a reload, with no Worktree', async (t) => {
  t.mock.method(QueryClient.prototype, 'prefetchQuery', () => Promise.resolve())
  const shown = await open(t, 'panel')
  shown.server.task = task(withoutWorktree)
  await shown.render()

  await shown.told(mergedResult)

  assert.match(shown.text(), /The Pull request is merged\./)
})

test('a field you did not type in follows a re-read, and one you did stays', async (t) => {
  const shown = await open(t)
  await shown.openDrawer()
  await type(shown.find('TEXTAREA')!, 'My own words')
  shown.server.assessment = () =>
    Promise.resolve(Response.json(assessment({ title: 'Renamed', body: 'Another body' })))

  await shown.rereadQuietly()

  assert.equal(shown.find('INPUT')!.value, 'Renamed')
  assert.equal(shown.find('TEXTAREA')!.value, 'My own words')
  await press(shown.merge()!)
  assert.equal(shown.presses[0].title, 'Renamed')
  assert.equal(shown.presses[0].body, 'My own words')
})

test('an edit that changes nothing the drawer shows keeps what was read ahead', async (t) => {
  const shown = await open(t)
  shown.server.assessment = held().response

  await shown.edit({ body: 'Another body' })
  await shown.told(progress())
  await shown.openDrawer()

  assert.equal(shown.asked.assessment, 1)
  assert.equal(disabled(shown.merge()!), false)
})

test('a Task renamed anywhere has the assessment read again, the drawer closed', async (t) => {
  const shown = await open(t)
  shown.server.title = 'Renamed'
  shown.server.assessment = () => Promise.resolve(Response.json(assessment({ title: 'Renamed' })))

  await shown.told(progress())
  await shown.openDrawer()

  assert.equal(shown.find('INPUT')!.value, 'Renamed')
  assert.equal(shown.asked.assessment, 2)
  await shown.told(progress())
  assert.equal(shown.asked.assessment, 2, 'once')
})

for (const age of [0, 61_000]) {
  test(`a Task renamed while the drawer is open asks nothing, the read ${age} ms old`, async (t) => {
    t.mock.timers.enable({ apis: ['Date'], now: 1_000_000 })
    const shown = await open(t)
    await shown.openDrawer()
    t.mock.timers.tick(age)
    shown.server.title = 'Renamed'
    shown.server.assessment = () => Promise.resolve(Response.json(assessment({ title: 'Renamed' })))

    await shown.told(progress())

    assert.equal(shown.asked.assessment, 1, 'no request')
    assert.equal(shown.find('INPUT')!.value, 'The title')

    await press(shown.find('BUTTON', 'Cancel')!)
    await shown.openDrawer()

    assert.equal(shown.find('INPUT')!.value, 'Renamed', 'the old title is not shown again')
    assert.equal(shown.asked.assessment, 2)
  })
}

test('Look again keeps the focus while it reads, and gives it to Cancel as it goes', async (t) => {
  t.mock.timers.enable({ apis: ['Date'], now: 1_000_000 })
  const shown = await open(t)
  t.mock.timers.tick(61_000)
  shown.server.assessment = () => Promise.resolve(new Response(null, { status: 502 }))
  await shown.openDrawer()
  const again = shown.find('BUTTON', 'Look again')!
  again.focus()
  const reading = held()
  shown.server.assessment = reading.response

  await press(again)

  assert.ok(page.activeElement === again)
  assert.equal(disabled(again), true)
  const asked = shown.asked.assessment
  await press(again)
  assert.equal(shown.asked.assessment, asked, 'not read twice at once')

  reading.answer(Response.json(assessment()))
  await settle()

  assert.equal(shown.find('BUTTON', 'Look again'), undefined)
  assert.ok(page.activeElement === shown.find('BUTTON', 'Cancel'))
})

test('Look again with nothing read yet gives the focus to Cancel too', async (t) => {
  t.mock.method(QueryClient.prototype, 'prefetchQuery', () => Promise.resolve())
  const shown = await open(t)
  shown.server.assessment = () => Promise.resolve(new Response(null, { status: 502 }))
  await shown.openDrawer()
  shown.server.assessment = held().response

  await press(shown.find('BUTTON', 'Look again')!)

  assert.ok(page.activeElement === shown.find('BUTTON', 'Cancel'))
})

const more = 'More ways to merge'
const skip = 'Merge without waiting for checks'

async function drawerThatWaits(t: TestContext) {
  const shown = await open(t)
  shown.server.assessment = () =>
    Promise.resolve(Response.json(assessment({ waits_for_checks: true })))
  await shown.rereadQuietly()
  await shown.openDrawer()
  const toggle = () =>
    shown.dialog()!.find((n) => n.nodeName === 'BUTTON' && n.attributes['aria-label'] === more)
  return { shown, toggle }
}

test('Merge waits for the checks, and the focus starts on Cancel', async (t) => {
  const { shown, toggle } = await drawerThatWaits(t)

  assert.ok(toggle())
  assert.equal(shown.find('BUTTON', skip), undefined, 'not offered until opened')
  assert.equal(page.activeElement.textContent, 'Cancel')
  assert.match(shown.text(), /It merges only once the checks allow it\./)

  await press(shown.merge()!)

  assert.equal(shown.presses[0].skip_checks, undefined)
})

test('the menu of Merge merges without waiting for checks', async (t) => {
  const { shown, toggle } = await drawerThatWaits(t)

  await press(toggle()!)
  const option = shown.find('BUTTON', skip)!
  assert.ok(page.activeElement === toggle(), 'a second Enter merges nothing')
  const buttons: string[] = []
  shown.dialog()!.find((n) => {
    if (n.nodeName === 'BUTTON') buttons.push(n.attributes['aria-label'] ?? n.textContent)
    return false
  })
  assert.equal(buttons[buttons.indexOf(more) + 1], skip, 'the next for Tab')
  await press(option)

  assert.equal(shown.presses[0].skip_checks, true)
  assert.equal(shown.dialog(), undefined)
})

test('Escape closes the menu of Merge and leaves the drawer open', async (t) => {
  const { shown, toggle } = await drawerThatWaits(t)
  await press(toggle()!)
  const option = shown.find('BUTTON', skip)!
  const stopped: boolean[] = []
  const key = Object.keys(option).find((name) => name.startsWith('__reactProps'))!
  const props = (option as unknown as Record<string, { onKeyDown: (e: object) => void }>)[key]

  await act(async () =>
    props.onKeyDown({ key: 'Escape', stopPropagation: () => stopped.push(true) }),
  )
  await settle()

  assert.deepEqual(stopped, [true], 'kept from the drawer')
  assert.equal(shown.find('BUTTON', skip), undefined)
  assert.ok(page.activeElement === toggle())
})

test('with nothing to wait for Merge has no menu', async (t) => {
  const shown = await open(t)
  await shown.openDrawer()

  assert.ok(shown.merge())
  assert.equal(
    shown.dialog()!.find((n) => n.attributes['aria-label'] === more),
    undefined,
  )
})

test('a waiting merge says so with its time, and Stop waiting stops it', async (t) => {
  t.mock.method(QueryClient.prototype, 'prefetchQuery', () => Promise.resolve())
  const shown = await open(t)
  const waiting = progress({
    state: 'working',
    mode: 'merge-open',
    seconds: 200,
    waiting_seconds: 185,
  })

  await shown.told(waiting) // as after a reload, or on another device

  assert.match(shown.text(), /Waiting for checks… · 3 min/)
  const stop = shown.find('BUTTON', 'Stop waiting')!
  shown.server.merge = () => Promise.resolve(Response.json(waiting))
  shown.server.progress = progress({ state: 'failed', message: 'You stopped waiting.' })
  await press(stop)

  assert.deepEqual(shown.posted, ['/api/tasks/1/merge/stop'])
  assert.equal(shown.find('BUTTON', 'Stop waiting'), undefined)
  assert.match(shown.text(), /You stopped waiting\./)
  assert.equal(page.activeElement.attributes.role, 'status', 'the focus is on the line')
  assert.equal(disabled(shown.find('BUTTON', 'Merge')!), false)
})

test('a stop that came too late says why', async (t) => {
  t.mock.method(QueryClient.prototype, 'prefetchQuery', () => Promise.resolve())
  const shown = await open(t)
  await shown.told(progress({ state: 'working', mode: 'merge-open', waiting_seconds: 1 }))
  shown.server.merge = () =>
    Promise.resolve(
      Response.json({ reason: 'merge_not_waiting', message: 'Too late.' }, { status: 409 }),
    )

  await press(shown.find('BUTTON', 'Stop waiting')!)

  assert.match(shown.text(), /Too late\./)
})

test('a merge that does not wait has no Stop waiting', async (t) => {
  t.mock.method(QueryClient.prototype, 'prefetchQuery', () => Promise.resolve())
  const shown = await open(t)

  await shown.told(progress({ state: 'working', mode: 'merge-open' }))

  assert.equal(shown.find('BUTTON', 'Stop waiting'), undefined)
})
