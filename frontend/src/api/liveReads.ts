/**
 * When the queries on screen are read again, once the server says something changed. A read under
 * way is never cancelled, or a page with many changes arriving would finish none. Instead each
 * query is followed on its own: a change during its read asks for one more after it, and its
 * reads begin at least `GAP_MS` apart. A connection made anew is the exception: see `connected`.
 */
import { notifyManager, type Query, type QueryClient, type QueryKey } from '@tanstack/react-query'

const GAP_MS = 1_000

type Followed = {
  /** A change has come that no read begun here has answered yet. */
  due: boolean
  /** When the latest read begun here did. */
  readAt: number
  timer?: ReturnType<typeof setTimeout>
}

export function liveReads(client: QueryClient, wanted: (queryKey: QueryKey) => boolean) {
  const cache = client.getQueryCache()
  const followed = new Map<Query, Followed>()
  let unsubscribe: (() => void) | undefined
  let connectedBefore = false

  function readWhenDue(query: Query, state: Followed) {
    // A read under way is waited for: its end calls back here.
    if (!state.due || query.state.fetchStatus !== 'idle') return
    // A read under way when the change came has taken the stale mark off as it ended.
    query.invalidate()
    if (!query.isActive()) {
      state.due = false // not on screen: read when it is next shown
      return
    }
    if (state.timer !== undefined) return
    const wait = state.readAt + GAP_MS - Date.now()
    if (wait > 0) {
      state.timer = setTimeout(() => {
        state.timer = undefined
        readWhenDue(query, state)
      }, wait)
      return
    }
    state.due = false
    state.readAt = Date.now()
    void client.refetchQueries(
      { queryKey: query.queryKey, exact: true, type: 'active' },
      { cancelRefetch: false },
    )
  }

  function listen() {
    return cache.subscribe((event) => {
      const state = followed.get(event.query)
      if (!state) return
      if (event.type === 'updated') readWhenDue(event.query, state)
      if (event.type === 'removed') {
        clearTimeout(state.timer)
        followed.delete(event.query)
      }
    })
  }

  /** With `replace` a read under way is cancelled, and one begun in its place at once. */
  function changed(replace = false) {
    unsubscribe ??= listen()
    notifyManager.batch(() => {
      for (const query of cache.findAll({ predicate: (query) => wanted(query.queryKey) })) {
        const state = followed.get(query) ?? { due: false, readAt: -Infinity }
        followed.set(query, state)
        state.due = true
        if (replace) {
          clearTimeout(state.timer)
          state.timer = undefined
          state.readAt = -Infinity
          void query.cancel({ revert: true })
        }
        query.invalidate()
        readWhenDue(query, state)
      }
    })
  }

  return {
    /** Marks all that is wanted as stale, and sees to it that what is on screen is read. */
    changed: () => changed(),
    /**
     * A connection to the server has opened: changes may have been missed while there was none.
     * After a lost one the reads under way are replaced, as one may hang on the dead connection.
     */
    connected() {
      changed(connectedBefore)
      connectedBefore = true
    },
    /** Begins no further read, for when the page is left. */
    stop() {
      unsubscribe?.()
      unsubscribe = undefined
      followed.forEach((state) => clearTimeout(state.timer))
      followed.clear()
    },
  }
}
