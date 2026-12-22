/**
 * What an open page does about the Notifications this browser shows: it goes where a tapped one
 * leads, and clears them all once it is looked at. The service worker shows them. This applies
 * whether or not the browser is still enabled.
 */

import { useEffect, useEffectEvent } from 'react'
import { BOARD_PATH, navigate, openRun, openTerminal, WORKFLOWS_PATH } from '../navigation'
import { isOpenRunMessage } from './runNotifications'
import { focusTimeLimitOf } from '../workflows/timeLimitFocus'
import { isProjectDraftWatched, openProjectDraft } from '../workflows/overlays'
import { projectIdOfDraftHash } from '../projects/projectDraft'

/** What the service worker sends the page it picked for a tapped Notification of a Session. */
type OpenTerminalMessage = { type: 'open-terminal'; taskId: number }

function isOpenTerminalMessage(data: unknown): data is OpenTerminalMessage {
  if (typeof data !== 'object' || data === null) return false
  const { type, taskId } = data as Partial<Record<keyof OpenTerminalMessage, unknown>>
  return type === 'open-terminal' && Number.isSafeInteger(taskId) && (taskId as number) > 0
}

/** What the service worker sends the page it picked for a tapped Notification of a Draft. */
function isOpenWorkflowsMessage(data: unknown): boolean {
  return (
    typeof data === 'object' && data !== null && (data as { type?: unknown }).type === 'open-workflows'
  )
}

/** What the service worker sends the page it picked for a tapped Notification of a Project Draft. */
type OpenProjectDraftMessage = { type: 'open-project-draft'; projectId: number }

function isOpenProjectDraftMessage(data: unknown): data is OpenProjectDraftMessage {
  if (typeof data !== 'object' || data === null) return false
  const { type, projectId } = data as Partial<Record<keyof OpenProjectDraftMessage, unknown>>
  return type === 'open-project-draft' && Number.isSafeInteger(projectId)
}

/** A window opened by such a tap has the Project in its address, which is taken off it. */
function takeDraftAddress() {
  const projectId = projectIdOfDraftHash(window.location.hash)
  if (projectId === null) return
  window.history.replaceState(window.history.state, '', window.location.pathname)
  openProjectDraft(projectId)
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
  takeDraftAddress()
  // Missing over plain HTTP to another machine, and in some browsers and private windows.
  const worker = navigator.serviceWorker
  if (!worker) return
  worker.addEventListener('message', (event) => {
    if (isOpenRunMessage(event.data)) {
      if (event.data.focus === 'time-limit') focusTimeLimitOf(event.data.runId)
      openRun(event.data.runId)
      return
    }
    if (isOpenProjectDraftMessage(event.data)) {
      // Where the page that answers is on screen it goes there itself, so that an Edit project
      // already open keeps what you typed.
      if (isProjectDraftWatched() || navigate(BOARD_PATH)) openProjectDraft(event.data.projectId)
      return
    }
    if (isOpenWorkflowsMessage(event.data)) {
      navigate(WORKFLOWS_PATH)
      return
    }
    if (!isOpenTerminalMessage(event.data)) return
    const { taskId } = event.data
    openTerminal(taskId)
    tapListeners.forEach((listener) => listener(taskId))
  })
  // Without this, messages wait until the page has finished loading.
  worker.startMessages()

  window.addEventListener('focus', clearIfLookedAt)
  // Coming back to a page, as on a phone, may show up as this rather than as focus.
  document.addEventListener('visibilitychange', clearIfLookedAt)
  clearIfLookedAt()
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
