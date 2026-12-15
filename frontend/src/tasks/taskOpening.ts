/**
 * Asking for a Task to be opened in cdeck from anywhere, such as a `T-42` in rendered markdown: the
 * board of its Project, with its panel open. The request waits here for the app, which may not be
 * mounted yet, as on the Focus view.
 */

import { BOARD_PATH, navigate } from '../navigation'
import { isBoardPath } from '../routes'

export type TaskOpening = { projectId: number; taskId: number }

let pending: TaskOpening | null = null
const listeners = new Set<() => void>()

/** Goes to the Task's board with its panel open, unless leaving the page was refused. */
export function openTaskInCdeck(request: TaskOpening) {
  pending = request
  navigate(BOARD_PATH)
  // The page may stay, as with unsaved changes the user chose not to leave: then it is dropped.
  if (!isBoardPath(window.location.pathname)) pending = null
  for (const listener of listeners) listener()
}

/**
 * Has the app act on requests: at once on one already waiting, and on each one made while it
 * listens. Returns how to stop.
 */
export function onTaskOpening(handler: (request: TaskOpening) => void) {
  const take = () => {
    const request = pending
    pending = null
    if (request) handler(request)
  }
  listeners.add(take)
  take()
  return () => void listeners.delete(take)
}
