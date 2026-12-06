/**
 * What stands between you and losing unsaved changes inside the app: whatever would take what
 * holds them off the screen asks `mayLeave` first. Closing or reloading the page is the
 * browser's to ask about.
 */

let guard: (() => boolean) | null = null

/** Have `ask` decide whether to leave, until the returned function is called. */
export function setLeaveGuard(ask: () => boolean): () => void {
  guard = ask
  return () => {
    if (guard === ask) guard = null
  }
}

/** Whether to go on and leave, asking you if there is something to lose. */
export function mayLeave(): boolean {
  return guard === null || guard()
}

/**
 * What becomes of a change of address from the page at `shown` to `to`. Where it is the same page
 * nothing is left, so you aren't asked; otherwise you leave it, or choose to stay.
 */
export function departure(shown: string, to: string): 'none' | 'leave' | 'stay' {
  if (to === shown) return 'none'
  return mayLeave() ? 'leave' : 'stay'
}
