/**
 * What stands between you and losing unsaved changes inside the app: whatever would take what
 * holds them off the screen asks `mayLeave` first. Closing or reloading the page is the
 * browser's to ask about.
 */

// Several things on the page can each have something to lose, as two forms of the board.
const guards = new Set<() => boolean>()

/** Have `ask` decide whether to leave, until the returned function is called. */
export function setLeaveGuard(ask: () => boolean): () => void {
  guards.add(ask)
  return () => {
    guards.delete(ask)
  }
}

// Whether `leaveUnasked` is under way.
let unasked = false

/** Whether to go on and leave, asking you about each thing there is to lose until you stay. */
export function mayLeave(): boolean {
  return unasked || [...guards].every((ask) => ask())
}

/**
 * Do `leave`, which goes elsewhere at once, without asking: for a form that has just been saved,
 * whose guard still stands until it is off the screen.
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
  return mayLeave() ? 'leave' : 'stay'
}
