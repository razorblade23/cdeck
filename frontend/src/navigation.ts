/** The app's own routing: the board at any path but those of the Focus view and the Terminals. */

import { useSyncExternalStore } from 'react'

const TERMINAL_PATH = /^\/tasks\/(\d+)\/terminal\/?$/
const FOCUS_VIEW_PATH = /^\/focus\/?$/

export const BOARD_PATH = '/'
export const FOCUS_PATH = '/focus'
export const terminalPath = (taskId: number) => `/tasks/${taskId}/terminal`

/**
 * Go to another of the app's paths, as a new entry in the browser's history. Going to the present
 * path does nothing.
 */
export function navigate(path: string) {
  if (path === window.location.pathname) return
  window.history.pushState(null, '', path)
  window.dispatchEvent(new PopStateEvent('popstate'))
}

export const openTerminal = (taskId: number) => navigate(terminalPath(taskId))

function subscribe(onChange: () => void) {
  window.addEventListener('popstate', onChange)
  return () => window.removeEventListener('popstate', onChange)
}

const usePath = () => useSyncExternalStore(subscribe, () => window.location.pathname)

/** The id of the Task whose Terminal the address asks for, or null for another page. */
export function useTerminalTaskId(): number | null {
  const match = TERMINAL_PATH.exec(usePath())
  return match ? Number(match[1]) : null
}

/** Whether the address asks for the Focus view. */
export function useIsFocusView(): boolean {
  return FOCUS_VIEW_PATH.test(usePath())
}
