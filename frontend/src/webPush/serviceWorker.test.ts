import assert from 'node:assert/strict'
import { readFileSync } from 'node:fs'
import { beforeEach, test } from 'node:test'

// public/service-worker.js is a plain script, so it is run here with a stubbed `self`.
const source = readFileSync(new URL('../../public/service-worker.js', import.meta.url), 'utf8')

type Shown = { title: string; options: Record<string, any> }
type Reply = { ok?: boolean; body?: unknown; raw?: string; throws?: boolean }

let listeners: Record<string, (event: any) => void>
let shown: Shown[]
let closed: string[]
let windows: any[]
let openWindow: (path: string) => Promise<void>
let requests: { url: string; init?: RequestInit }[]
let replies: Record<string, Reply>

beforeEach(() => {
  listeners = {}
  shown = []
  closed = []
  windows = []
  requests = []
  replies = {}
  openWindow = async () => {}
  const self = {
    addEventListener: (name: string, listener: (event: any) => void) => (listeners[name] = listener),
    skipWaiting: () => {},
    registration: {
      showNotification: async (title: string, options: Record<string, any>) => {
        shown.push({ title, options })
      },
      getNotifications: async ({ tag }: { tag: string }) => [{ close: () => closed.push(tag) }],
    },
    clients: { matchAll: async () => windows, openWindow: (path: string) => openWindow(path) },
  }
  globalThis.fetch = (async (url: string, init?: RequestInit) => {
    requests.push({ url, init })
    const reply = replies[`${init?.method ?? 'GET'} ${url}`] ?? { ok: true, body: {} }
    if (reply.throws) throw new TypeError('network down')
    const text = reply.raw ?? JSON.stringify(reply.body)
    return new Response(text, { status: reply.ok === false ? 409 : 200 })
  }) as typeof fetch
  new Function('self', source)(self)
})

const GATE = {
  kind: 'run',
  event: 'gate',
  run_id: 7,
  task_id: 3,
  task_title: 'Fix it',
  project_name: 'mine',
  text: 'Post the brief?',
  title: 'T-3 · Fix it',
  body: 'Post the brief?\nmine',
}
const WITH_ANSWERS = { ...GATE, step_id: 41, answers: ['go', 'no'] }

async function push(message: unknown) {
  let done: Promise<unknown> = Promise.resolve()
  listeners.push({ data: { json: () => message }, waitUntil: (p: Promise<unknown>) => (done = p) })
  await done
}

async function click(data: unknown, action = '') {
  let done: Promise<unknown> = Promise.resolve()
  listeners.notificationclick({
    action,
    notification: { data, close: () => closed.push('clicked') },
    waitUntil: (p: Promise<unknown>) => (done = p),
  })
  await done
}

const the = { answers: ['go', 'no'], stepId: 41, runId: 7, taskTitle: 'Fix it', shownTitle: 'T-3 · Fix it' }
const TEXT = 'GET /api/runs/7/text-change'
const ANSWER = 'POST /api/runs/7/answer'

test('a gate message with two answers is shown with two buttons and what they stand for', async () => {
  await push(WITH_ANSWERS)
  const [{ title, options }] = shown
  assert.equal(title, 'T-3 · Fix it')
  assert.equal(options.body, 'Post the brief?\nmine')
  assert.equal(options.tag, 'run-7')
  assert.equal(options.renotify, true)
  assert.deepEqual(
    options.actions.map((a: any) => a.title),
    ['go', 'no'],
  )
  assert.deepEqual(options.data.answers, ['go', 'no'])
  assert.equal(options.data.stepId, 41)
  assert.equal(options.data.runId, 7)
})

test('a gate message without answers is shown without buttons', async () => {
  await push(GATE)
  assert.equal(shown[0].options.actions, undefined)
  assert.deepEqual(shown[0].options.data, { runId: 7, focus: undefined })
})

test('a tap on the body follows to the Run page as before', async () => {
  const opened: string[] = []
  openWindow = async (path) => void opened.push(path)
  await click({ ...the })
  assert.deepEqual(opened, ['/runs/7'])
  assert.deepEqual(requests, [])
})

test('a button answers the Gate when the text is unchanged, without opening a window', async () => {
  const opened: string[] = []
  openWindow = async (path) => void opened.push(path)
  replies[TEXT] = { body: { changed: false } }
  await click(the, 'answer-1')
  assert.deepEqual(
    requests.map((r) => r.url),
    ['/api/runs/7/text-change', '/api/runs/7/answer'],
  )
  assert.equal(requests[0].init?.credentials, 'same-origin')
  const post = requests[1].init!
  assert.deepEqual(JSON.parse(post.body as string), { answer: 'no', expected_step: 41 })
  assert.equal(post.credentials, 'same-origin')
  assert.equal(Object.keys(post.headers as object).some((h) => /author/i.test(h)), false)
  assert.deepEqual(opened, [])
  const { title, options } = shown[0]
  assert.equal(title, 'T-3 · Fix it')
  assert.equal(options.body, 'Answered no.\nFix it')
  assert.equal(options.tag, 'run-7')
  assert.equal(options.renotify, undefined)
  assert.equal(options.actions, undefined)
})

for (const changed of [true, null]) {
  test(`a changed text (${changed}) answers nothing and follows to the Run page`, async () => {
    const opened: string[] = []
    openWindow = async (path) => void opened.push(path)
    replies[TEXT] = { body: { changed } }
    await click(the, 'answer-0')
    assert.deepEqual(
      requests.map((r) => r.url),
      ['/api/runs/7/text-change'],
    )
    assert.deepEqual(opened, ['/runs/7'])
    assert.deepEqual(shown, [])
  })

  test(`a changed text (${changed}) shows a replacement when no window can be opened`, async () => {
    openWindow = async () => {
      throw new Error('needs a tap')
    }
    replies[TEXT] = { body: { changed } }
    await click(the, 'answer-0')
    assert.equal(requests.length, 1)
    const { options } = shown[0]
    assert.equal(options.body, 'The Task changed since the Run started. Open the Gate in cdeck.')
    assert.equal(options.tag, 'run-7')
    assert.equal(options.renotify, undefined)
    assert.equal(options.actions, undefined)
  })
}

for (const reason of ['run_not_at_gate', 'gate_moved_on']) {
  test(`an answer refused with ${reason} says it was answered already`, async () => {
    replies[TEXT] = { body: { changed: false } }
    replies[ANSWER] = { ok: false, body: { reason, message: 'x' } }
    await click(the, 'answer-0')
    assert.equal(shown[0].options.body, 'Already answered in cdeck.\nFix it')
  })
}

test('any other failure says why the answer failed', async () => {
  replies[TEXT] = { body: { changed: false } }
  replies[ANSWER] = { ok: false, body: { reason: 'answer_not_offered', message: 'Not offered.' } }
  await click(the, 'answer-0')
  assert.equal(shown[0].options.body, "Couldn't answer: Not offered.\nFix it")

  shown.length = 0
  replies[ANSWER] = { ok: false, raw: '<html>' }
  await click(the, 'answer-0')
  assert.match(shown[0].options.body, /^Couldn't answer: .+/)

  shown.length = 0
  replies[ANSWER] = { throws: true }
  await click(the, 'answer-0')
  assert.equal(shown[0].options.body, "Couldn't answer: network down\nFix it")
})

test('a Draft message is shown with its title and body, and a tap opens the Workflows page', async () => {
  await push({
    kind: 'draft',
    file_id: 'flow',
    title: 'Draft: flow',
    body: 'Change to Workflow file: Adds a step.\nT-3 · Fix it',
  })
  const [{ title, options }] = shown
  assert.equal(title, 'Draft: flow')
  assert.equal(options.body, 'Change to Workflow file: Adds a step.\nT-3 · Fix it')
  assert.equal(options.tag, 'draft-flow')

  const opened: string[] = []
  openWindow = async (path) => void opened.push(path)
  await click(options.data)
  assert.deepEqual(opened, ['/workflows'])
})

const PROJECT_DRAFT = {
  kind: 'project-draft',
  project_id: 4,
  task_id: 12,
  reason: 'why',
  title: 'Draft: mine',
  body: 'Kinds, Areas and Tracks: why',
}

test('a Project Draft message is shown in place of the one the Project has', async () => {
  await push(PROJECT_DRAFT)
  const [{ title, options }] = shown
  assert.equal(title, 'Draft: mine')
  assert.equal(options.body, 'Kinds, Areas and Tracks: why')
  assert.equal(options.tag, 'project-draft-4')
  assert.equal(options.renotify, true)
  assert.deepEqual(options.data, { draftProject: 4 })
})

test('a tap on a Project Draft opens a window at its address', async () => {
  const opened: string[] = []
  openWindow = async (path) => void opened.push(path)
  await click({ draftProject: 4 })
  assert.deepEqual(opened, ['/board#project-draft-4'])
})

test('a tap on a Project Draft asks an open window to go there', async () => {
  const posted: unknown[] = []
  windows = [
    {
      url: 'http://cdeck/',
      focused: true,
      postMessage: (message: unknown) => posted.push(message),
      focus: async () => {},
    },
  ]
  await click({ draftProject: 4 })
  assert.deepEqual(posted, [{ type: 'open-project-draft', projectId: 4 }])
})
