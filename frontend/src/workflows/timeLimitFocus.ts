/**
 * Where a tapped near-limit Notification lands: on the Run page's time line and its +15 min and
 * +30 min buttons. A window that was open is told by the service worker; one it opens has
 * `#time-limit` in its address.
 */

const HASH = '#time-limit'
let wanted: number | null = null
const listeners = new Set<() => void>()

/** Ask the page of this Run to bring its time line into view and focus it, once it shows. */
export function focusTimeLimitOf(runId: number) {
  wanted = runId
  listeners.forEach((listener) => listener())
}

/** Calls `listener` when a Notification asks for the time line, for a page already showing it. */
export function onTimeLimitFocus(listener: () => void): () => void {
  listeners.add(listener)
  return () => void listeners.delete(listener)
}

/** Whether the time line of this Run is to take the focus now; asked by that line. */
export function takeTimeLimitFocus(runId: number): boolean {
  const fromAddress = window.location.hash === HASH
  if (wanted !== runId && !fromAddress) return false
  wanted = null
  if (fromAddress) {
    window.history.replaceState(window.history.state, '', window.location.pathname)
  }
  return true
}
