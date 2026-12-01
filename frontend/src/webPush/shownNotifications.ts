/**
 * What an open page does about the Notifications this browser shows: it goes where a tapped one
 * leads, and clears them all once it is looked at. The service worker shows them. This applies
 * whether or not the browser is still enabled.
 */

import { useEffect, useEffectEvent } from 'react'
import { BOARD_PATH, navigate, openTerminal } from '../navigation'
import { openRunDrawer } from '../workflows/overlays'
import { isOpenRunMessage, runIdOfSearch, RUN_QUERY } from './runNotifications'

/** What the service worker sends the page it picked for a tapped Notification of a Session. */
type OpenTerminalMessage = { type: 'open-terminal'; taskId: number }

function isOpenTerminalMessage(data: unknown): data is OpenTerminalMessage {
  if (typeof data !== 'object' || data === null) return false
  const { type, taskId } = data as Partial<Record<keyof OpenTerminalMessage, unknown>>
  return type === 'open-terminal' && Number.isSafeInteger(taskId) && (taskId as number) > 0
}

const tapListeners = new Set<(taskId: number) => void>()

/**
 * Calls `onTap` with the Task's id each time a tapped Notification leads the page to a Task's
 * Terminal, even if the page was there already.
 */
export function useNotificationTap(onTap: (taskId: number) => void) {
  const tapped = useEffectEvent(onTap)
  useEffect(() => {
    const listener = (taskId: number) => tapped(taskId)
    tapListeners.add(listener)
    return () => void tapListeners.delete(listener)
  }, [])
}

/** Call once, as the page loads, so that no tap is missed. */
export function handleShownNotifications() {
  // Missing over plain HTTP to another machine, and in some browsers and private windows.
  const worker = navigator.serviceWorker
  if (!worker) return
  worker.addEventListener('message', (event) => {
    if (isOpenRunMessage(event.data)) {
      showRun(event.data.runId)
      return
    }
    if (!isOpenTerminalMessage(event.data)) return
    const { taskId } = event.data
    openTerminal(taskId)
    tapListeners.forEach((listener) => listener(taskId))
  })
  // A window opened by a tapped Notification of a Run names the Run in its address.
  const runId = runIdOfSearch(window.location.search)
  if (runId !== null) {
    const address = new URL(window.location.href)
    address.searchParams.delete(RUN_QUERY)
    window.history.replaceState(window.history.state, '', address)
    showRun(runId)
  }
  // Without this, messages wait until the page has finished loading.
  worker.startMessages()

  window.addEventListener('focus', clearIfLookedAt)
  // Coming back to a page, as on a phone, may show up as this rather than as focus.
  document.addEventListener('visibilitychange', clearIfLookedAt)
  clearIfLookedAt()
}

/** Opens the Run's drawer, which is on the board, so from the Focus view or a Terminal too. */
function showRun(runId: number) {
  navigate(BOARD_PATH)
  openRunDrawer(runId)
}

/** Closes this browser's Notifications, if this page is visible and focused. */
function clearIfLookedAt() {
  if (document.visibilityState !== 'visible' || !document.hasFocus()) return
  // Should it fail, they stay until dismissed or until the next time.
  void clear().catch(() => {})
}

async function clear() {
  const registration = await navigator.serviceWorker.getRegistration()
  const shown = (await registration?.getNotifications()) ?? []
  shown.forEach((notification) => notification.close())
}
