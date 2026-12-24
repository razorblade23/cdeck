// How long to wait before each try to reconnect in a row, the last one from then on.
const RETRY_DELAYS_MS = [500, 1000, 2000, 5000]
// How long each try in a row is given to show the Session, the last one from then on. The first is
// above the server's 2 s timeout of tmux, so that its explanation still arrives.
const CONNECTION_LIMITS_MS = [5000, 10_000, 20_000]
// A connection that showed the Session this long ends the row.
const SETTLED_MS = 5000
// A connection younger than this is left open as the page comes back, as one return can be told of
// by several events.
const FRESH_MS = 1000

/** What a connection tells of itself. */
export type ConnectionEvents = {
  /** The Session is now shown live. */
  drawn: () => void
  /** It has closed by itself. */
  closed: () => void
}

/** A connection, from when it begins to be made. */
export type Connection = {
  /** Disconnect, after which nothing more is heard from it. */
  close: () => void
  /**
   * Show that it is over, and say whether to try again, which there is no use in once there is
   * nothing to connect to.
   */
  end: () => boolean
}

/** The clock, timers and page, as the browser has them. */
export type Environment = {
  now: () => number
  setTimeout: (run: () => void, ms: number) => unknown
  clearTimeout: (timer: unknown) => void
  window: EventTarget
  document: EventTarget & { readonly visibilityState: string }
}

/**
 * Keeps a connection open, making each with `open`. A lost one is tried again, and so is one that
 * takes too long to show the Session. As the page comes back, a connection not live is tried at
 * once. Returns a function that disconnects and stops.
 */
export function keepConnected(
  open: (events: ConnectionEvents) => Connection,
  env: Environment,
): () => void {
  let connection: Connection | undefined // the present one, until it is over
  let timer: unknown // the present connection's limit, or the wait for the next
  let startedAt = 0
  let liveSince: number | undefined
  let waits = 0 // the retries in a row, by which each waits longer
  let failedTries = 0 // those of them that failed, by which each is given longer
  let done = false // whether there is to be no further try

  function connect() {
    startedAt = env.now()
    liveSince = undefined
    let current: Connection | undefined = undefined
    // What a connection no longer the present one says is late, and nothing.
    current = open({
      drawn: () => {
        if (connection !== current) return
        env.clearTimeout(timer)
        liveSince = env.now()
      },
      closed: () => {
        if (connection === current) over()
      },
    })
    connection = current
    setLimit()
  }

  /** Times the present connection's limit, from when it began. */
  function setLimit() {
    const age = env.now() - startedAt
    timer = env.setTimeout(abandon, inRow(CONNECTION_LIMITS_MS, failedTries) - age)
  }

  function abandon() {
    connection?.close() // not waiting for it to close, which can be late on a dead network
    over()
  }

  const inRow = (times: number[], count: number) => times[Math.min(count, times.length - 1)]

  /** Ends the present connection, and says whether to try again. */
  function end(): boolean {
    env.clearTimeout(timer)
    const ended = connection!
    connection = undefined
    done = !ended.end()
    return !done
  }

  function over() {
    const settled = liveSince !== undefined && env.now() - liveSince >= SETTLED_MS
    if (!end()) return
    // The loss of a settled connection starts the row over, and is no failed try.
    if (settled) waits = failedTries = 0
    else failedTries++
    timer = env.setTimeout(connect, inRow(RETRY_DELAYS_MS, waits++))
  }

  function comeBack() {
    if (done || (connection && liveSince !== undefined)) return
    waits = failedTries = 0
    if (connection) {
      if (env.now() - startedAt < FRESH_MS) {
        env.clearTimeout(timer)
        setLimit() // the first again, as the row has started over
        return
      }
      connection.close()
      if (!end()) return
    }
    env.clearTimeout(timer)
    connect()
  }

  const onVisibility = () => {
    if (env.document.visibilityState === 'visible') comeBack()
  }
  const onPageShow = (event: Event) => {
    if ((event as Event & { persisted?: boolean }).persisted) comeBack()
  }
  env.document.addEventListener('visibilitychange', onVisibility)
  env.window.addEventListener('pageshow', onPageShow)
  env.window.addEventListener('online', comeBack)
  connect()

  return () => {
    done = true
    env.clearTimeout(timer)
    env.document.removeEventListener('visibilitychange', onVisibility)
    env.window.removeEventListener('pageshow', onPageShow)
    env.window.removeEventListener('online', comeBack)
    connection?.close()
    connection = undefined
  }
}
