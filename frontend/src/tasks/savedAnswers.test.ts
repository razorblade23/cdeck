import assert from 'node:assert/strict'
import { test, type TestContext } from 'node:test'
import { fileURLToPath } from 'node:url'
import { QueryClient, QueryClientProvider, QueryObserver } from '@tanstack/react-query'
import { act, createElement } from 'react'
import { runnerImport } from 'vite'
import { liveReads } from '../api/liveReads.ts'

// The saves of the pages, through their hooks, while the server is slow to be read: what each
// answers with shows at once, and no read begun before it puts the old state back.

/** As much of a browser as React asks of a page that draws nothing. */
const container = {
  nodeType: 1,
  nodeName: 'DIV',
  tagName: 'DIV',
  ownerDocument: { nodeType: 9, addEventListener() {}, removeEventListener() {} },
  namespaceURI: 'http://www.w3.org/1999/xhtml',
  addEventListener() {},
  removeEventListener() {},
}
Object.assign(globalThis, {
  window: Object.assign(globalThis, { HTMLIFrameElement: class {} }),
  IS_REACT_ACT_ENVIRONMENT: true,
})

const load = async <T>(path: string) =>
  (
    await runnerImport<T>(fileURLToPath(new URL(path, import.meta.url)), {
      configFile: false,
      logLevel: 'error',
    })
  ).module
const api = await load<typeof import('./api')>('./api.ts')
const { createRoot } = await import('react-dom/client')

type Card = Record<string, unknown> & { id: number; title: string }
type Board = Record<'now' | 'next' | 'later' | 'done' | 'intake', Card[]> & {
  done_total: number
  wip: { count: number; target: number; cap: number; over_target: boolean }
  sync_status: object
}

const task = (id: number, changes: Record<string, unknown> = {}): Card => ({
  id,
  number: id,
  project_id: 1,
  title: `Task ${id}`,
  body: null,
  column: 'later',
  position: 0,
  parent_id: null,
  ancestors: [],
  children: [],
  child_progress: null,
  blocked_child_ids: [],
  finished_at: null,
  handoff_note: null,
  has_session: false,
  ...changes,
})

const board = (columns: Partial<Board> = {}): Board => ({
  now: [],
  next: [],
  later: [],
  done: [],
  intake: [],
  done_total: 0,
  done_limit: 2,
  wip: { count: 0, target: 2, cap: 3, over_target: false },
  sync_status: { last_synced_at: null, last_error: null },
  ...columns,
} as Board)

const note = (id: number, changes: Record<string, unknown> = {}) => ({
  id,
  task_id: 1,
  task_number: 1,
  text: `Note ${id}`,
  category: null,
  superseded: null,
  supersedes: [],
  ...changes,
})

const VIEW = ['board', 1, { allDone: false }]
const ALL_DONE = ['board', 1, { allDone: true }]
const CHILDREN = ['board', 1, { allDone: false, withChildren: true }]
const OTHER = ['board', 2, { allDone: false }]

/** The page with these hooks in use, and a server whose reads answer only when told to. */
async function open<T>(t: TestContext, hooks: () => T) {
  const client = new QueryClient({ defaultOptions: { queries: { retry: false } } })
  const reads: { url: string; answer: (found: unknown) => void }[] = []
  /** What the next save is answered with. */
  const save = { answer: undefined as unknown, status: 200 }
  t.mock.method(globalThis, 'fetch', (url: string, init: RequestInit) => {
    if (init.method !== 'GET') {
      return Promise.resolve(
        save.status === 204
          ? new Response(null, { status: 204 })
          : Response.json(save.answer, { status: save.status }),
      )
    }
    return new Promise<Response>((resolve) => {
      reads.push({ url, answer: (found) => resolve(Response.json(found)) })
    })
  })
  const root = createRoot(container as unknown as Element)
  let used: T
  function Page() {
    used = hooks()
    return null
  }
  await act(async () =>
    root.render(createElement(QueryClientProvider, { client }, createElement(Page))),
  )
  t.after(async () => {
    await act(async () => root.unmount())
    client.clear()
  })

  /** A query already read, and on screen, so that it is read again when stale. */
  function shows(queryKey: readonly unknown[], data: unknown) {
    client.setQueryData(queryKey, data)
    const observer = new QueryObserver(client, {
      queryKey,
      staleTime: Infinity,
      queryFn: () => api_get(queryKey.map(String).join('/')),
    })
    t.after(observer.subscribe(() => {}))
  }
  const api_get = async (name: string) => (await fetch(name, { method: 'GET' })).json()

  /** Saves, which must be over while every read is still held. */
  async function saving<R>(answer: unknown, run: () => Promise<R>, status = 200) {
    save.answer = answer
    save.status = status
    let result: { value: R } | { error: Error } | undefined
    await act(async () => {
      void run().then(
        (value) => (result = { value }),
        (error: Error) => (result = { error }),
      )
      await new Promise((resolve) => setTimeout(resolve, 10))
    })
    return result
  }

  return {
    client,
    reads,
    shows,
    saving,
    hooks: () => used,
    of: <D = Board>(queryKey: readonly unknown[]) => client.getQueryData<D>(queryKey)!,
  }
}

const ids = (cards: Card[]) => cards.map((card) => card.id)
const titles = (cards: Card[]) => cards.map((card) => card.title)

test('a new Task is on every view of its board at once, and once only', async (t) => {
  const page = await open(t, () => api.useCreateTask(1))
  const before = board({ later: [task(1)] })
  page.shows(VIEW, before)
  page.shows(CHILDREN, before)
  page.shows(OTHER, board())

  const done = await page.saving(task(2, { position: 1 }), () =>
    page.hooks().mutateAsync({ title: 'Task 2', column: 'later' }),
  )

  assert.ok(done, 'the save is over while the boards are still being read')
  assert.deepEqual(ids(page.of(VIEW).later), [1, 2])
  assert.deepEqual(ids(page.of(CHILDREN).later), [1, 2])
  assert.deepEqual(ids(page.of(OTHER).later), [])
  assert.ok(page.reads.length >= 3, 'the boards are read again behind it')
})

test('a new Task in Now is on every Project’s board, with its Project’s name', async (t) => {
  const page = await open(t, () => api.useCreateTask(1))
  page.shows(VIEW, board())
  page.shows(OTHER, board())
  page.client.setQueryData(['projects'], [{ id: 1, name: 'One' }])

  await page.saving(task(2, { column: 'now' }), () =>
    page.hooks().mutateAsync({ title: 'Task 2', column: 'now' }),
  )

  for (const view of [VIEW, OTHER]) {
    assert.deepEqual(ids(page.of(view).now), [2])
    assert.equal(page.of(view).now[0].project_name, 'One')
    assert.deepEqual(page.of(view).wip, { count: 1, target: 2, cap: 3, over_target: false })
  }
})

test('a new Child Task shows in its Parent Task, and gets no Card', async (t) => {
  const page = await open(t, () => api.useCreateTask(1))
  const parent = task(1)
  page.shows(VIEW, board({ later: [parent] }))
  page.shows(CHILDREN, board({ later: [parent] }))
  page.shows(['board', 'task', 1], parent)
  const child = task(2, { parent_id: 1, ancestors: [{ id: 1, column: 'later' }] })

  await page.saving(child, () => page.hooks().mutateAsync({ title: 'Task 2', column: 'later', parent_id: 1 }))

  assert.deepEqual(ids(page.of(VIEW).later), [1])
  assert.deepEqual(ids(page.of(CHILDREN).later), [2, 1])
  for (const shown of [page.of(VIEW).later[0], page.of<Card>(['board', 'task', 1])]) {
    assert.deepEqual(shown.children, [
      { id: 2, number: 2, title: 'Task 2', column: 'later', latest_run_state: null },
    ])
    assert.deepEqual(shown.child_progress, { done: 0, total: 1 })
  }
})

test('an edited title and text show on the Card and the Task read by itself', async (t) => {
  const page = await open(t, () => api.useUpdateTask(2))
  page.shows(VIEW, board({ later: [task(1), task(2, { position: 1 })] }))
  page.shows(['board', 'task', 2], task(2, { position: 1 }))
  page.shows(['board', 'task-number', 1, 2], task(2, { position: 1 }))

  await page.saving(task(2, { position: 1, title: 'New', body: 'Text' }), () =>
    page.hooks().mutateAsync({ title: 'New', body: 'Text' }),
  )

  assert.deepEqual(titles(page.of(VIEW).later), ['Task 1', 'New'])
  assert.equal(page.of<Card>(['board', 'task', 2]).body, 'Text')
  assert.equal(page.of<Card>(['board', 'task-number', 1, 2]).title, 'New')
})

test('a read begun before the save does not put the old state back', async (t) => {
  const page = await open(t, () => api.useUpdateTask(1))
  const old = board({ later: [task(1)] })
  page.shows(VIEW, old)
  // One begun by a change message, and a first one, with nothing read yet.
  const live = liveReads(page.client, () => true)
  t.after(() => live.stop())
  await act(async () => live.changed())
  const first = new QueryObserver(page.client, {
    queryKey: ['board', 'task', 1],
    queryFn: async () => (await fetch('/api/first', { method: 'GET' })).json(),
  })
  t.after(first.subscribe(() => {}))
  const underWay = [...page.reads]
  assert.equal(underWay.length, 2)

  await page.saving(task(1, { title: 'New' }), () => page.hooks().mutateAsync({ title: 'New' }))
  await act(async () => {
    underWay[0].answer(old)
    underWay[1].answer(task(1))
    await new Promise((resolve) => setTimeout(resolve, 10))
  })

  assert.deepEqual(titles(page.of(VIEW).later), ['New'])
  assert.equal(page.of<Card>(['board', 'task', 1]).title, 'New')
})

test('a moved Card is in its new Column, and counted there', async (t) => {
  const page = await open(t, () => api.useMoveTask(null))
  const card = task(2, { position: 1 })
  page.shows(VIEW, board({ later: [task(1), card] }))
  page.shows(ALL_DONE, board({ later: [task(1), card] }))

  await page.saving(task(2, { column: 'done', finished_at: '2027-01-02T00:00:00Z' }), () =>
    page.hooks().mutateAsync({ taskId: 2, column: 'done', position: 0 } as never),
  )

  for (const view of [VIEW, ALL_DONE]) {
    assert.deepEqual(ids(page.of(view).later), [1])
    assert.deepEqual(ids(page.of(view).done), [2])
    assert.equal(page.of(view).done_total, 1)
  }
})

test('Done keeps to its limit, and an old Done that is edited does not come into it', async (t) => {
  const page = await open(t, () => api.useUpdateTask(9))
  const done = (id: number, day: number) =>
    task(id, { column: 'done', finished_at: `2027-01-0${day}T00:00:00Z` })
  page.shows(VIEW, board({ done: [done(3, 3), done(2, 2)], done_total: 3 }))
  page.shows(ALL_DONE, board({ done: [done(3, 3), done(2, 2), done(9, 1)], done_total: 3 }))

  await page.saving({ ...done(9, 1), title: 'New' }, () =>
    page.hooks().mutateAsync({ title: 'New' }),
  )

  assert.deepEqual(ids(page.of(VIEW).done), [3, 2])
  assert.equal(page.of(VIEW).done_total, 3)
  assert.deepEqual(titles(page.of(ALL_DONE).done), ['Task 3', 'Task 2', 'New'])
})

test('a save with a Swap waits for the boards, and takes nothing out of Now itself', async (t) => {
  const page = await open(t, () => ({
    move: api.useMoveTask(1),
    create: api.useCreateTask(1),
    session: api.useOpenSession(),
  }))
  const swap = { swap_out_task_id: 1, swap_destination: 'next' }
  const now = task(1, { column: 'now', project_name: 'One' })
  const requests = [
    () => page.hooks().move.mutateAsync({ taskId: 2, column: 'now', position: 0, ...swap } as never),
    () => page.hooks().create.mutateAsync({ title: 'Task 2', column: 'now', ...swap } as never),
    () =>
      page
        .hooks()
        .session.mutateAsync({ taskId: 2, projectId: 1, resume: true, ...swap } as never),
  ]
  page.shows(VIEW, board())

  for (const request of requests) {
    await act(async () => {
      page.client.setQueryData(VIEW, board({ now: [now], later: [task(2)] }))
    })
    page.reads.splice(0)
    let over = false
    await page.saving(task(2, { column: 'now' }), () => request().then(() => (over = true)))

    assert.equal(over, false, 'the save is not over before the boards are read')
    // The server drops a Swap when Now has room again, and doesn't say so.
    assert.ok(ids(page.of(VIEW).now).includes(1))

    await act(async () => {
      page.reads.splice(0).forEach((read) => read.answer(board({ now: [task(2)] })))
      await new Promise((resolve) => setTimeout(resolve, 10))
    })
    assert.equal(over, true)
    assert.deepEqual(ids(page.of(VIEW).now), [2])
  }
})

/** A Task under the Tasks given, the topmost first. */
const below = (id: number, above: number[], changes: Record<string, unknown> = {}) =>
  task(id, {
    parent_id: above.at(-1),
    parent_number: above.at(-1),
    parent_title: `Task ${above.at(-1)}`,
    ancestor_ids: above,
    ancestor_numbers: above,
    ancestors: above.map((one) => ({ id: one, number: one, title: `Task ${one}`, column: 'later' })),
    ...changes,
  })

test('a Task deleted with its Child Tasks takes everything below it off every board', async (t) => {
  const page = await open(t, () => api.useDeleteTask(1))
  const child = below(2, [1], { column: 'now' })
  const grandchild = below(3, [1, 2], { column: 'done' })
  const other = task(4, { column: 'now' })
  const done = task(1, { column: 'done' })
  const wip = { count: 2, target: 2, cap: 3, over_target: false }
  page.shows(VIEW, board({ now: [child, other], done: [done], done_total: 1, wip }))
  page.shows(CHILDREN, board({ now: [child, other], done: [grandchild, done], done_total: 1, wip }))
  page.shows(OTHER, board({ now: [child, other], wip }))

  await page.saving(
    undefined,
    () => page.hooks().mutateAsync({ children: 'delete' } as never),
    204,
  )

  for (const view of [VIEW, CHILDREN, OTHER]) {
    assert.deepEqual(ids(page.of(view).now), [4])
    assert.deepEqual(ids(page.of(view).done), [])
    assert.equal(page.of(view).wip.count, 1)
  }
  assert.equal(page.of(VIEW).done_total, 0)
  assert.equal(page.of(CHILDREN).done_total, 0)
})

test('the Child Tasks kept of a deleted Task pass to its Parent Task at once', async (t) => {
  const page = await open(t, () => api.useDeleteTask(2))
  const grandchild = below(3, [1, 2], { column: 'now' })
  const listed = { id: 3, number: 3, title: 'Task 3', column: 'now', latest_run_state: 'failed' }
  const gone = below(2, [1], { children: [listed], child_progress: { done: 0, total: 1 } })
  page.shows(VIEW, board({ now: [grandchild, below(5, [2], { column: 'now' })] }))
  page.shows(['board', 'task', 2], gone)
  page.shows(
    ['board', 'task', 1],
    task(1, {
      children: [{ id: 2, number: 2, title: 'Task 2', column: 'later', latest_run_state: null }],
      child_progress: { done: 0, total: 1 },
    }),
  )

  await page.saving(undefined, () => page.hooks().mutateAsync({ children: 'keep' } as never), 204)

  const [under, free] = page.of(VIEW).now
  assert.deepEqual(
    [under.parent_id, under.parent_number, under.parent_title, under.ancestor_ids],
    [1, 1, 'Task 1', [1]],
  )
  assert.deepEqual([free.parent_id, free.parent_title, free.ancestors], [null, null, []])
  assert.deepEqual(page.of<Card>(['board', 'task', 1]).children, [listed])
})

test('the Child Tasks finished as wontfix with their Parent Task leave Now at once', async (t) => {
  const page = await open(t, () => api.useMoveTask(1))
  const parked = below(4, [1], { column: 'intake' })
  page.shows(
    VIEW,
    board({ now: [below(2, [1], { column: 'now' })], later: [task(1)], intake: [parked] }),
  )
  const finished = task(1, { column: 'done', finished_at: '2027-01-02T00:00:00Z' })

  await page.saving(finished, () =>
    page.hooks().mutateAsync({
      taskId: 1,
      column: 'done',
      position: 0,
      finish_children: 'wontfix',
    } as never),
  )

  assert.deepEqual(ids(page.of(VIEW).now), [])
  assert.deepEqual(ids(page.of(VIEW).done), [1])
  // One waiting in Intake under a Task that isn't there is none of those finished.
  assert.deepEqual(ids(page.of(VIEW).intake), [4])
})

const NOTES = ['board', 'notes', 1]

test('a new, edited, marked and deleted Note show at once', async (t) => {
  const page = await open(t, () => ({
    add: api.useAddNote(1),
    edit: api.useEditNote(),
    mark: api.useMarkNote(1),
    remove: api.useDeleteNote(),
  }))
  page.shows(NOTES, [note(1)])
  const notes = () => page.of<ReturnType<typeof note>[]>(NOTES)

  await page.saving(note(2), () => page.hooks().add.mutateAsync({ text: 'Note 2' }))
  assert.deepEqual(
    notes().map((n) => n.id),
    [1, 2],
  )

  await page.saving(note(2, { text: 'Edited' }), () =>
    page.hooks().edit.mutateAsync({ id: 2, text: 'Edited', from: 'Note 2' }),
  )
  assert.equal(notes()[1].text, 'Edited')

  const superseded = { note_id: 2, task_id: 1, task_number: 1 }
  await page.saving(note(1, { superseded }), () =>
    page.hooks().mark.mutateAsync({ id: 1, by: { noteId: 2 } }),
  )
  assert.deepEqual(notes()[0].superseded, superseded)
  assert.deepEqual(notes()[1].supersedes, [{ note_id: 1, task_id: 1, task_number: 1 }])

  await page.saving(undefined, () => page.hooks().remove.mutateAsync(2), 204)
  assert.deepEqual(notes(), [note(1)])
})

test('a deleted Task leaves the boards at once', async (t) => {
  const page = await open(t, () => api.useDeleteTask(2))
  page.shows(VIEW, board({ done: [task(2, { column: 'done' })], done_total: 1 }))

  const done = await page.saving(undefined, () => page.hooks().mutateAsync({} as never), 204)

  assert.ok(done)
  assert.deepEqual(ids(page.of(VIEW).done), [])
  assert.equal(page.of(VIEW).done_total, 0)
})

test('a stopped Session leaves the list of live Sessions at once', async (t) => {
  const page = await open(t, () => api.useStopSession())
  page.shows(VIEW, board({ now: [task(1, { column: 'now', has_session: true })] }))
  page.shows(['board', 'sessions'], { list: [{ task_id: 1 }], error: null })

  await page.saving(task(1, { column: 'now' }), () => page.hooks().mutateAsync(1))

  assert.equal(page.of(VIEW).now[0].has_session, false)
  assert.deepEqual(page.of(['board', 'sessions']), { list: [], error: null })
})

test('the Handoff note is saved, and its editor told, without waiting', async (t) => {
  const saved: string[] = []
  const page = await open(t, () => api.useSetHandoffNote(1, (_, text) => saved.push(text)))
  page.shows(VIEW, board({ later: [task(1)] }))
  const handoff = { text: 'Here', at: '2027-01-01T00:00:00Z' }

  await page.saving(task(1, { handoff_note: handoff }), () => page.hooks().mutateAsync('Here'))

  assert.deepEqual(saved, ['Here'])
  assert.deepEqual(page.of(VIEW).later[0].handoff_note, handoff)
})

test('a Sync that has answered shows when it was', async (t) => {
  const page = await open(t, () => api.useSyncProject(1))
  page.shows(VIEW, board())
  page.shows(OTHER, board())
  const status = { last_synced_at: '2027-01-01T00:00:00Z', last_error: null }

  assert.ok(await page.saving(status, () => page.hooks().mutateAsync()))

  assert.deepEqual(page.of(VIEW).sync_status, status)
  assert.deepEqual(page.of(OTHER).sync_status, { last_synced_at: null, last_error: null })
})

test('a refused save says why at once, and changes nothing shown', async (t) => {
  const page = await open(t, () => ({
    update: api.useUpdateTask(1),
    move: api.useMoveTask(1),
    remove: api.useDeleteTask(1),
  }))
  const before = board({ later: [task(1)] })
  page.shows(VIEW, before)
  const refusal = { message: 'No.' }

  for (const run of [
    () => page.hooks().update.mutateAsync({ title: '' }),
    () => page.hooks().move.mutateAsync({ taskId: 1, column: 'done', position: 0 } as never),
    () => page.hooks().remove.mutateAsync({} as never),
  ]) {
    const result = await page.saving(refusal, run as () => Promise<unknown>, 409)
    assert.ok(result && 'error' in result)
    assert.equal(result.error.message, 'No.')
    assert.deepEqual(page.of(VIEW), before)
  }
})

test('files added to a Note are waited for until the Note is read, not the boards', async (t) => {
  const page = await open(t, () => api.useAttachFiles())
  page.shows(VIEW, board())
  page.shows(NOTES, [note(1)])
  let failed: unknown
  await act(async () => {
    void page
      .hooks()({ taskId: 1, noteId: 1 }, [])
      .then((found) => (failed = found))
    await new Promise((resolve) => setTimeout(resolve, 10))
  })
  assert.equal(failed, undefined, 'the Note is still being read')

  await act(async () => {
    page.reads.find((read) => read.url === 'board/notes/1')!.answer([note(1)])
    await new Promise((resolve) => setTimeout(resolve, 10))
  })
  assert.deepEqual(failed, [])
})

test('an edited Idea moves between the lists of the Inbox at once', async (t) => {
  const ideas = await load<typeof import('../ideas/api')>('../ideas/api.ts')
  const page = await open(t, () => ideas.useUpdateIdea(1))
  const idea = { id: 1, text: 'Old', project_id: 1, state: 'open', created_at: '2027-01-01' }
  page.shows(['ideas', 'all'], [idea])
  page.shows(['ideas', 1], [idea])
  page.shows(['ideas', 2], [])

  const saved = { ...idea, text: 'New', project_id: 2 }
  assert.ok(await page.saving(saved, () => page.hooks().mutateAsync({ text: 'New' })))

  assert.deepEqual(page.of(['ideas', 'all']), [saved])
  assert.deepEqual(page.of(['ideas', 1]), [])
  assert.deepEqual(page.of(['ideas', 2]), [saved])
})

test('a Run’s answer shows on its page without waiting', async (t) => {
  const workflows = await load<typeof import('../workflows/api')>('../workflows/api.ts')
  const page = await open(t, () => workflows.useAnswer(4))
  page.shows(['runs', 4], { id: 4, state: 'at_gate' })

  const saved = { id: 4, state: 'running' }
  assert.ok(await page.saving(saved, () => page.hooks().mutateAsync({ answer: 'Yes' } as never)))

  assert.deepEqual(page.of(['runs', 4]), saved)
})

test('a changed Assessment offers no Run by the pick made before it', async (t) => {
  const page = await open(t, () => api.useSetAssessment(1))
  const picks = ['projects', 1, 'track-picks']
  page.shows(picks, [{ task_id: 1 }, { task_id: 2 }])

  assert.ok(
    await page.saving(task(1), () =>
      page.hooks().mutateAsync({ kind: 'bug', effort: 'small', areas: [] }),
    ),
  )

  assert.deepEqual(page.of(picks), [{ task_id: 2 }])
})

const marked = (page: { of: <D>(key: readonly unknown[]) => D }, id: number) => [
  page.of<Board>(VIEW).next.find((card) => card.id === id)!.has_unfinished_run,
  page.of<Card>(['board', 'task', id]).has_unfinished_run,
]

test('a Task whose Run a request has begun or ended is marked so at once', async (t) => {
  const workflows = await load<typeof import('../workflows/api')>('../workflows/api.ts')
  const page = await open(t, () => ({
    next: workflows.useBeginRunNext(1),
    children: workflows.useBeginRunChildren(1),
    track: workflows.useTrackRun(1),
    dispatch: workflows.useDispatch(1),
    cancel: workflows.useCancelRun(4),
  }))
  const run = (state: string, task_id = 1) => ({ id: 4, task_id, state, follow_on: null })
  const fresh = (id: number) => task(id, { column: 'next', has_unfinished_run: false })
  const reset = () =>
    act(async () => {
      page.client.setQueryData(VIEW, board({ next: [fresh(1), fresh(2)] }))
      page.client.setQueryData(['board', 'task', 1], fresh(1))
      page.client.setQueryData(['board', 'task', 2], fresh(2))
    })
  page.shows(VIEW, board())
  page.shows(['board', 'task', 1], fresh(1))
  page.shows(['board', 'task', 2], fresh(2))

  await reset()
  const begun = { runs: [run('queued', 1), run('running', 2)], failed: null }
  assert.ok(
    await page.saving(begun, () => page.hooks().next.mutateAsync({ taskIds: [1, 2], digest: '' })),
  )
  assert.deepEqual([...marked(page, 1), ...marked(page, 2)], [true, true, true, true])

  for (const request of [
    () => page.hooks().children.mutateAsync({} as never),
    () => page.hooks().track.mutateAsync({ approved: null }),
    () => page.hooks().dispatch.mutateAsync({ workflowId: 'w', approved: null }),
  ]) {
    await reset()
    assert.ok(await page.saving(run('queued'), request as () => Promise<unknown>))
    assert.deepEqual([...marked(page, 1), ...marked(page, 2)], [true, true, false, false])
  }

  assert.ok(await page.saving(run('cancelled'), () => page.hooks().cancel.mutateAsync()))
  assert.deepEqual(marked(page, 1), [false, false])
})
