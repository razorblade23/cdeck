/** The app's own routing: the board at any path, except for the Terminal of a Task. */

import { useSyncExternalStore } from 'react'

const TERMINAL_PATH = /^\/tasks\/(\d+)\/terminal\/?$/

export const BOARD_PATH = '/'
export const terminalPath = (taskId: number) => `/tasks/${taskId}/terminal`

/** Go to another of the app's paths, as a new entry in the browser's history. */
export function navigate(path: string) {
  window.history.pushState(null, '', path)
  window.dispatchEvent(new PopStateEvent('popstate'))
}

function subscribe(onChange: () => void) {
  window.addEventListener('popstate', onChange)
  return () => window.removeEventListener('popstate', onChange)
}

/** The id of the Task whose Terminal the address asks for, or null for the board. */
export function useTerminalTaskId(): number | null {
  const path = useSyncExternalStore(subscribe, () => window.location.pathname)
  const match = TERMINAL_PATH.exec(path)
  return match ? Number(match[1]) : null
}
