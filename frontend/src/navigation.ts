/** The app's own routing: the Desk at `/` and at any path no page has, the Board, the Focus view, the Workflows page, a Run's page and the Terminals each at their own. */

import { useEffect, useEffectEvent, useSyncExternalStore } from 'react'
import { layersWithEntry, type Layer } from './historyLayers'
import { panelPlacement, subscribePanelPlacement } from './layout'
import { departure } from './leaveGuard'
import { BOARD_PATH, DESK_PATH, WORKFLOWS_PATH, isBoardPath, isWorkflowsPath, runIdOfPath, runPath } from './routes'

const TERMINAL_PATH = /^\/tasks\/(\d+)\/terminal\/?$/
const FOCUS_VIEW_PATH = /^\/focus\/?$/

export { BOARD_PATH, DESK_PATH, WORKFLOWS_PATH }
export const FOCUS_PATH = '/focus'
export const terminalPath = (taskId: number) => `/tasks/${taskId}/terminal`

/**
 * Go to another of the app's paths, as a new entry in the browser's history. Going to the present
 * path does nothing. From a history entry that stands for something open over the page (see
 * useBackToClose), the new path takes that entry's place, so that going back skips it. With
 * unsaved changes that `path` would take off the screen you are asked first (see leaveGuard).
 * Returns whether the app is at `path` now, which it isn't if you chose to stay.
 */
export function navigate(path: string): boolean {
  const leaving = departure(window.location.pathname, path)
  if (leaving !== 'leave') return leaving === 'none'
  if (historyDepth() > 0) window.history.replaceState(null, '', path)
  else window.history.pushState(null, '', path)
  entriesOfOurs++ // the page left is behind the new one either way
  window.history.scrollRestoration = 'auto' // not that of what was open over the page left
  shownPath = path
  window.dispatchEvent(new PopStateEvent('popstate'))
  return true
}

export const openTerminal = (taskId: number) => navigate(terminalPath(taskId))
export const openRun = (runId: number) => navigate(runPath(runId))

// How many pages navigate() has left and the browser has not gone back to: whether there is a page
// of ours to go back to.
let entriesOfOurs = 0

/**
 * Leaves a page for the one before it, as the browser's back does, or for the board when the page
 * was where this tab began, as with a Notification opening it. Home is the Desk.
 */
export function goBackOrHome() {
  if (entriesOfOurs > 0) window.history.back()
  else navigate(DESK_PATH)
}

function subscribe(onChange: () => void) {
  window.addEventListener('popstate', onChange)
  return () => window.removeEventListener('popstate', onChange)
}

/** The path of the page on screen. */
export const useCurrentPath = () => usePath()

const usePath = () => useSyncExternalStore(subscribe, () => window.location.pathname)

// What is open over the page, such as a panel or a dialog, as the way to close each, the one
// opened last at the end. Where `layersWithEntry` says so each gets a history entry of its own, of
// the same path, for the browser's back button to leave. An entry's depth is how many are open at it.
const openLayers: Layer[] = []
// The path of the page on screen, to go back to should leaving it be refused.
let shownPath = window.location.pathname
// Whether a history.go() is under way: it takes effect later, with a popstate.
let goingBack = false

function historyDepth(): number {
  return (window.history.state as { depth?: number } | null)?.depth ?? 0
}

const layersWanted = () => layersWithEntry(openLayers, panelPlacement())

/** Adds or leaves history entries until there is one for each layer that is to have one. */
function matchHistory() {
  if (goingBack) return
  const wanted = layersWanted()
  const surplus = historyDepth() - wanted
  if (surplus > 0) {
    goingBack = true
    window.history.go(-surplus)
    return
  }
  if (surplus < 0 && panelPlacement() === 'page') {
    // The page is scrolled to the top under what fills it, which the browser would go back to:
    // whoever fills the page puts the scroll position back.
    window.history.scrollRestoration = 'manual'
  }
  for (let depth = historyDepth() + 1; depth <= wanted; depth++) {
    window.history.pushState({ depth }, '')
  }
}

/** Once back at the page itself, leaves its scroll position to the browser again. */
function restoreScrollRestoration() {
  // Later, as the browser acts on it after the popstate.
  setTimeout(() => {
    if (historyDepth() === 0) window.history.scrollRestoration = 'auto'
  })
}

/**
 * Calls `then` once the entry of what has just closed has been left, if it had one, and the browser
 * has put back the scroll position it kept with the page's own.
 */
export function afterClosing(then: () => void) {
  // Later, as the entry is left only after what closed has gone.
  setTimeout(() => {
    if (goingBack) window.addEventListener('popstate', () => setTimeout(then), { once: true })
    else then()
  })
}

subscribePanelPlacement(matchHistory)
window.addEventListener('popstate', (event) => {
  if (!event.isTrusted) return // navigate()'s own
  restoreScrollRestoration()
  if (goingBack && window.location.pathname !== shownPath) {
    // A page was opened while our own going back was under way, as by a press that also closed
    // what was open, and that took its address away again: open it once more.
    window.history.pushState(null, '', shownPath)
    goingBack = false
    matchHistory()
    return
  }
  // The browser's back or forward has already changed the address. This listener is the first,
  // so that putting it back keeps the page on screen.
  if (departure(shownPath, window.location.pathname) === 'stay') {
    window.history.pushState(null, '', shownPath)
    goingBack = false
    matchHistory()
    return
  }
  if (window.location.pathname !== shownPath && entriesOfOurs > 0) entriesOfOurs--
  shownPath = window.location.pathname
  const closing = layersWanted() > 0 ? openLayers.slice(historyDepth()) : []
  if (goingBack || closing.length === 0) {
    // Our own going back has arrived, or there is nothing to close. An entry left over from
    // something no longer open is then left too.
    goingBack = false
    matchHistory()
  } else {
    const kept = closing.reverse().map((layer) => layer.close())
    if (kept.includes(STAY)) matchHistory() // the entry just left is wanted again
  }
})
// A reload keeps its entry's depth, but nothing open: go back to the page's own entry, so that the
// next back isn't spent on it.
matchHistory()

/** What `onClose` of useBackToClose returns to stay open, as when you choose to keep editing. */
export const STAY = 'stay'

/**
 * In the phone layout, has the browser's back button (Android's back) call `onClose` instead of
 * leaving the page, while `open`. Of several open at once, back closes only the one opened last.
 * `onClose` must end in `open` turning false or the caller being unmounted, or return `STAY`. In
 * a wider window the back button is left alone, except while something open `fillsPage`: above
 * 900 px back then closes that, after whatever is open over it.
 */
export function useBackToClose(
  onClose: () => unknown,
  open = true,
  { fillsPage = false }: { fillsPage?: boolean } = {},
) {
  const close = useEffectEvent(onClose)
  useEffect(() => {
    if (!open) return
    // Listed in the wide layout too, so that the order holds should the window narrow.
    const layer = { close: () => close(), fillsPage }
    openLayers.push(layer)
    // Later, so that what opens and closes at once, or is mounted twice over, settles first.
    queueMicrotask(matchHistory)
    return () => {
      openLayers.splice(openLayers.indexOf(layer), 1)
      queueMicrotask(matchHistory)
    }
  }, [open, fillsPage])
}

/** The id of the Task whose Terminal the address asks for, or null for another page. */
export function useTerminalTaskId(): number | null {
  const match = TERMINAL_PATH.exec(usePath())
  return match ? Number(match[1]) : null
}

/** Whether the address asks for the Board. */
export function useIsBoardPage(): boolean {
  return isBoardPath(usePath())
}

/** Whether the address asks for the Focus view. */
export function useIsFocusView(): boolean {
  return FOCUS_VIEW_PATH.test(usePath())
}

/** Whether the address asks for the Workflows page. */
export function useIsWorkflowsPage(): boolean {
  return isWorkflowsPath(usePath())
}

/** The id of the Run whose page the address asks for, or null for another page. */
export function useRunPageId(): number | null {
  return runIdOfPath(usePath())
}
