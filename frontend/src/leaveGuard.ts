/**
 * What stands between you and losing unsaved changes inside the app: whatever would take what
 * holds them off the screen asks `mayLeave` first. A change of address asks nothing of what stays
 * on screen at the new address. Closing or reloading the page is the browser's to ask about.
 */

// Several things on the page can each have something to lose, as two forms of the board.
type Guard = { ask: () => boolean; keptAt?: (path: string) => boolean }

const guards = new Set<Guard>()

/**
 * Have `ask` decide whether to leave, until the returned function is called. It isn't asked about
 * a change of address to a path that `keptAt` says keeps what it guards on screen.
 */
export function setLeaveGuard(ask: () => boolean, keptAt?: (path: string) => boolean): () => void {
  const guard = { ask, keptAt }
  guards.add(guard)
  return () => {
    guards.delete(guard)
  }
}

// Whether `leaveUnasked` is under way.
let unasked = false

/**
 * Whether to go on and leave, asking you about each thing there is to lose until you stay. With
 * `to`, the address gone to, what stays on screen there is not asked about.
 */
export function mayLeave(to?: string): boolean {
  if (unasked) return true
  return [...guards].every(({ ask, keptAt }) => (to !== undefined && keptAt?.(to)) || ask())
}

/**
 * Do `leave`, which goes elsewhere at once, without asking: for a form that has just been saved,
 * whose guard still stands until it is off the screen, or where you have already been asked.
 */
export function leaveUnasked(leave: () => void) {
  unasked = true
  try {
    leave()
  } finally {
    unasked = false
  }
}

/**
 * What becomes of a change of address from the page at `shown` to `to`. Where it is the same page
 * nothing is left, so you aren't asked; otherwise you leave it, or choose to stay.
 */
export function departure(shown: string, to: string): 'none' | 'leave' | 'stay' {
  if (to === shown) return 'none'
  return mayLeave(to) ? 'leave' : 'stay'
}
