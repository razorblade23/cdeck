import assert from 'node:assert/strict'
import { test } from 'node:test'
import { keepConnected, type ConnectionEvents } from './reconnect.ts'

type Socket = {
  events: ConnectionEvents
  openedAt: number
  closed: boolean
  ended: boolean
}

/**
 * A connection kept over a fake socket, clock, timers and page. `again` is what each connection
 * says of its end: whether there is still something to connect to.
 */
function setup() {
  let now = 0
  let nextTimer = 1
  const timers = new Map<number, { at: number; run: () => void }>()
  const sockets: Socket[] = []
  const world = { again: true }

  const listeners = new Set<string>()
  function target() {
    const events = new EventTarget()
    return Object.assign(events, {
      addEventListener(type: string, listener: EventListener) {
        listeners.add(type)
        EventTarget.prototype.addEventListener.call(events, type, listener)
      },
      removeEventListener(type: string, listener: EventListener) {
        listeners.delete(type)
        EventTarget.prototype.removeEventListener.call(events, type, listener)
      },
    })
  }
  const window = target()
  const document = Object.assign(target(), { visibilityState: 'visible' })

  const stop = keepConnected(
    (events) => {
      const socket = { events, openedAt: now, closed: false, ended: false }
      sockets.push(socket)
      return {
        close: () => {
          socket.closed = true
        },
        end: () => {
          socket.ended = true
          return world.again
        },
      }
    },
    {
      now: () => now,
      setTimeout: (run, ms) => {
        timers.set(nextTimer, { at: now + ms, run })
        return nextTimer++
      },
      clearTimeout: (id) => void timers.delete(id as number),
      window,
      document,
    },
  )

  /** Lets the time pass, running each timer as it falls due. */
  function pass(ms: number) {
    const until = now + ms
    for (;;) {
      const due = [...timers].filter(([, t]) => t.at <= until).sort((a, b) => a[1].at - b[1].at)[0]
      if (due === undefined) break
      timers.delete(due[0])
      now = due[1].at
      due[1].run()
    }
    now = until
  }

  function visibility(state = 'visible') {
    document.visibilityState = state
    document.dispatchEvent(new Event('visibilitychange'))
  }
  const pageshow = (persisted: boolean) =>
    window.dispatchEvent(Object.assign(new Event('pageshow'), { persisted }))
  const online = () => window.dispatchEvent(new Event('online'))

  const last = () => sockets[sockets.length - 1]

  return { world, sockets, last, timers, listeners, stop, pass, visibility, pageshow, online }
}

/** How long each of the next `count` connections that hang is given. */
function limits(t: ReturnType<typeof setup>, count: number): number[] {
  return Array.from({ length: count }, () => {
    const socket = t.last()
    const made = t.sockets.length
    let waited = 0
    while (!socket.ended) {
      t.pass(100)
      waited += 100
    }
    while (t.sockets.length === made) t.pass(100)
    return waited
  })
}

test('a connection that hangs is abandoned at its limit, and another follows', () => {
  const t = setup()

  t.pass(4999)
  assert.equal(t.last().closed, false)
  t.pass(1)

  assert.equal(t.sockets[0].closed, true)
  assert.equal(t.sockets[0].ended, true)
  t.pass(500)
  assert.equal(t.sockets.length, 2)
})

test('limits run 5, 10, 20, 20 s over tries in a row', () => {
  const t = setup()

  assert.deepEqual(limits(t, 4), [5000, 10000, 20000, 20000])
})

test('a try that closed counts too, and the retry waits run 0.5, 1, 2, 5, 5 s', () => {
  const t = setup()

  for (const wait of [500, 1000, 2000, 5000, 5000]) {
    const made = t.sockets.length
    t.last().events.closed()
    t.pass(wait - 1)
    assert.equal(t.sockets.length, made)
    t.pass(1)
    assert.equal(t.sockets.length, made + 1)
  }
  assert.deepEqual(limits(t, 1), [20000])
})

test('5 s of live time start the count over, and less does not', () => {
  const t = setup()
  t.last().events.closed()
  t.pass(500)

  t.last().events.drawn()
  t.pass(4999)
  t.last().events.closed()
  t.pass(1000)
  assert.equal(t.sockets.length, 3)

  t.last().events.drawn()
  t.pass(5000)
  t.last().events.closed()
  t.pass(500)
  assert.equal(t.sockets.length, 4)
  assert.deepEqual(limits(t, 1), [5000])
})

test('a live connection is never abandoned', () => {
  const t = setup()
  t.last().events.drawn()

  t.pass(60_000)

  assert.equal(t.sockets.length, 1)
  assert.equal(t.last().closed, false)
})

test('a close with nothing left to connect to ends it, returns included', () => {
  const t = setup()
  t.world.again = false

  t.last().events.closed()
  t.pass(60_000)
  t.visibility()
  t.pageshow(true)
  t.online()

  assert.equal(t.sockets.length, 1)
})

test('an abandoned connection that had learnt there is nothing left is not retried', () => {
  const t = setup()
  t.world.again = false

  t.pass(60_000)
  t.online()

  assert.equal(t.sockets.length, 1)
})

for (const [name, comeBack] of Object.entries({
  visibilitychange: (t: ReturnType<typeof setup>) => t.visibility(),
  'pageshow when restored': (t: ReturnType<typeof setup>) => t.pageshow(true),
  online: (t: ReturnType<typeof setup>) => t.online(),
})) {
  test(`${name} during a retry wait tries at once, with the count reset`, () => {
    const t = setup()
    for (const wait of [500, 1000, 2000]) {
      t.last().events.closed()
      t.pass(wait)
    }
    t.last().events.closed()

    comeBack(t)

    assert.equal(t.sockets.length, 5)
    assert.equal(t.timers.size, 1) // the new connection's limit, the waiting retry being gone
    assert.deepEqual(limits(t, 2), [5000, 10000])
  })
}

test('a page going hidden, or shown for the first time, is no return', () => {
  const t = setup()
  t.last().events.closed()

  t.visibility('hidden')
  t.pageshow(false)

  assert.equal(t.sockets.length, 1)
})

test('a return replaces a connection that hangs', () => {
  const t = setup()
  limits(t, 2)
  const hanging = t.last()
  t.pass(1000)

  t.visibility()

  assert.equal(hanging.closed, true)
  assert.equal(t.last().openedAt, hanging.openedAt + 1000)
  assert.deepEqual(limits(t, 1), [5000])
})

test('the events of one return make one new connection', () => {
  const t = setup()
  t.pass(3000)

  t.visibility()
  t.pageshow(true)
  t.pass(999)
  t.online()

  assert.equal(t.sockets.length, 2)
})

test('a connection too new to replace on return gets the first limit, from when it began', () => {
  const t = setup()
  limits(t, 3)
  t.pass(500)

  t.visibility()
  t.pageshow(true)
  t.online()

  assert.equal(t.sockets.length, 4)
  assert.equal(t.timers.size, 1)
  t.pass(4499)
  assert.equal(t.last().closed, false)
  t.pass(1)
  assert.equal(t.last().closed, true)
  t.pass(499)
  assert.equal(t.sockets.length, 4)
  t.pass(1)
  assert.equal(t.sockets.length, 5)
  assert.deepEqual(limits(t, 1), [10000])
})

test('a return leaves a live connection alone', () => {
  const t = setup()
  t.last().events.drawn()
  t.pass(10_000)

  t.visibility()
  t.pageshow(true)
  t.online()

  assert.equal(t.sockets.length, 1)
  assert.equal(t.last().closed, false)
})

test('late events from an abandoned connection have no effect', () => {
  const t = setup()
  const old = t.last()
  t.pass(5000)
  t.pass(500)
  old.ended = false

  old.events.drawn()
  old.events.closed()

  assert.equal(old.ended, false)
  assert.equal(t.timers.size, 1) // still the present connection's limit
  t.pass(10_000)
  assert.equal(t.last().closed, true)
})

test('stopping leaves no timer, listener or socket', () => {
  for (const reach of ['connecting', 'live', 'waiting']) {
    const t = setup()
    assert.equal(t.listeners.size, 3)
    if (reach === 'live') t.last().events.drawn()
    if (reach === 'waiting') t.last().events.closed()
    const socket = t.last()

    t.stop()

    assert.equal(t.timers.size, 0, reach)
    assert.equal(t.listeners.size, 0, reach)
    if (reach !== 'waiting') assert.equal(socket.closed, true, reach)
    socket.events.closed()
    t.visibility()
    t.online()
    assert.equal(t.timers.size, 0, reach)
    assert.equal(t.sockets.length, 1, reach)
  }
})
