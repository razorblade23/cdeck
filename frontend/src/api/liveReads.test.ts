import assert from 'node:assert/strict'
import { test, type TestContext } from 'node:test'
import { QueryClient, QueryObserver } from '@tanstack/react-query'
import { liveReads } from './liveReads.ts'

/** A page on a fake clock, whose queries are read from a server that answers when told to. */
function open(t: TestContext) {
  t.mock.timers.enable({ apis: ['setTimeout', 'Date'], now: 1_000_000 })
  const client = new QueryClient({ defaultOptions: { queries: { retry: false } } })
  const live = liveReads(client, (queryKey) => queryKey[0] !== 'comments')
  t.after(() => {
    live.stop()
    client.clear()
  })

  /** Moves the clock on, and lets what became due happen. */
  async function pass(ms: number) {
    for (let left = ms; ; left -= 50) {
      t.mock.timers.tick(Math.min(left, 50))
      await new Promise((done) => setImmediate(done))
      if (left <= 50) return
    }
  }

  /** What the server stores; a read answers with what was there when it began. */
  const server = { version: 1 }

  function query(name: string) {
    const answers: (() => void)[] = []
    const read = { started: 0, aborted: 0 }
    const observer = new QueryObserver(client, {
      queryKey: [name],
      staleTime: Infinity,
      queryFn: ({ signal }) => {
        read.started++
        const seen = server.version
        signal.addEventListener('abort', () => read.aborted++)
        return new Promise<number>((resolve) => answers.push(() => resolve(seen)))
      },
    })
    let leave = observer.subscribe(() => {})
    return {
      read,
      leave: () => leave(),
      comeBack: () => (leave = observer.subscribe(() => {})),
      /** Answers all reads under way. */
      async answer() {
        answers.splice(0).forEach((resolve) => resolve())
        await pass(0)
      },
      shown: () => client.getQueryData<number>([name]),
      stale: () => client.getQueryState([name])?.isInvalidated,
    }
  }

  /** A query already read, as one on a page that has been open for a while. */
  async function settled(name: string) {
    const opened = query(name)
    await opened.answer()
    return opened
  }

  /** Something changes on the server, which says so. */
  async function change() {
    server.version++
    live.changed()
    await pass(0)
  }

  return { client, live, server, pass, query, settled, change }
}

test('the first change after quiet is acted on at once', async (t) => {
  const page = open(t)
  const board = await page.settled('board')

  await page.change()
  assert.equal(board.read.started, 2)
  await board.answer()
  assert.equal(board.shown(), 2)

  await page.pass(5_000)
  await page.change()
  assert.equal(board.read.started, 3)
})

test('a read under way when a change comes is not cancelled, and is read once more', async (t) => {
  const page = open(t)
  const board = page.query('board')

  await page.change()
  assert.deepEqual(board.read, { started: 1, aborted: 0 })

  await board.answer()
  assert.equal(board.shown(), 1)
  assert.deepEqual(board.read, { started: 2, aborted: 0 })
  await board.answer()
  assert.equal(board.shown(), 2)

  await page.pass(5_000)
  assert.equal(board.read.started, 2)
})

test('many changes during a read are followed by one read', async (t) => {
  const page = open(t)
  const board = page.query('board')

  for (let i = 0; i < 5; i++) await page.change()
  await board.answer()
  await page.pass(5_000)
  await board.answer()
  await page.pass(5_000)

  assert.deepEqual(board.read, { started: 2, aborted: 0 })
  assert.equal(board.shown(), 6)
})

test('a slow read holds up no other', async (t) => {
  const page = open(t)
  const slow = await page.settled('desk')
  const fast = await page.settled('board')

  await page.change()
  await fast.answer()
  await page.pass(1_000)
  await page.change()
  await fast.answer()

  assert.equal(fast.shown(), 3)
  assert.deepEqual(slow.read, { started: 2, aborted: 0 })
  await slow.answer()
  await slow.answer()
  assert.equal(slow.shown(), 3)
})

test('under a stream of changes a query is read about once a second, and ends up right', async (t) => {
  const page = open(t)
  const board = await page.settled('board')

  // Four changes a second for five seconds, each read answered at once.
  for (let i = 0; i < 20; i++) {
    await page.change()
    await board.answer()
    await page.pass(250)
    await board.answer()
  }
  // The read it began with, the one of the first change, and one a second after that.
  assert.equal(board.read.started, 7)

  await page.pass(1_000)
  await board.answer()
  assert.equal(board.shown(), 21)
  assert.equal(board.read.aborted, 0)
})

test('a query not on screen is marked stale and not read', async (t) => {
  const page = open(t)
  const board = await page.settled('board')
  board.leave()

  await page.change()
  await page.pass(5_000)

  assert.equal(board.read.started, 1)
  assert.equal(board.stale(), true)
})

test('a query left while it is being read is marked stale once read', async (t) => {
  const page = open(t)
  const board = page.query('board')
  await page.change()
  board.leave()

  await board.answer()
  await page.pass(5_000)

  assert.equal(board.read.started, 1)
  assert.equal(board.stale(), true)
})

test('a query left before its next read is due is not read, and stays stale', async (t) => {
  const page = open(t)
  const board = await page.settled('board')
  await page.change()
  await board.answer()
  await page.change()
  board.leave()

  await page.pass(5_000)

  assert.equal(board.read.started, 2)
  assert.equal(board.stale(), true)
})

test('the queries left out are left alone', async (t) => {
  const page = open(t)
  const comments = await page.settled('comments')

  await page.change()

  assert.equal(comments.read.started, 1)
  assert.equal(comments.stale(), false)
})

test('the first connection leaves a read under way to finish', async (t) => {
  const page = open(t)
  const board = page.query('board')

  page.live.connected()
  await page.pass(0)

  assert.deepEqual(board.read, { started: 1, aborted: 0 })
  await board.answer()
  await board.answer()
  assert.equal(board.shown(), 1)
  assert.equal(board.read.started, 2)
})

test('a new connection rereads all on screen, replacing the reads under way', async (t) => {
  const page = open(t)
  page.live.connected()
  const board = await page.settled('board')
  const desk = await page.settled('desk')
  const comments = page.query('comments')
  // One read that hangs on the connection about to be lost, and a first one of another.
  await page.change()
  const first = page.query('task')

  // What changed while there was no connection was never said.
  page.server.version = 9
  page.live.connected()
  await page.pass(0)

  assert.deepEqual(board.read, { started: 3, aborted: 1 })
  assert.deepEqual(desk.read, { started: 3, aborted: 1 })
  assert.deepEqual(first.read, { started: 2, aborted: 1 })
  assert.deepEqual(comments.read, { started: 1, aborted: 0 })
  await board.answer()
  await desk.answer()
  await first.answer()
  assert.deepEqual([board.shown(), desk.shown(), first.shown()], [9, 9, 9])

  await page.pass(5_000)
  assert.equal(board.read.started, 3)
})

test('once the page is left, nothing more is read', async (t) => {
  const page = open(t)
  const board = await page.settled('board')
  const desk = await page.settled('desk')
  await page.change()
  await board.answer()
  await page.change() // board waits for its second to pass, desk for its read to end

  page.live.stop()
  await desk.answer()
  await page.pass(5_000)

  assert.equal(board.read.started, 2)
  assert.equal(desk.read.started, 2)
})
