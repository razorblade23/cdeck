import { useSyncExternalStore } from 'react'

/** What is open over the board: held outside the Cards that open it. */
function openState<T>() {
  let value: T | null = null
  const listeners = new Set<() => void>()
  const set = (next: T | null) => {
    value = next
    listeners.forEach((listener) => listener())
  }
  const use = () =>
    useSyncExternalStore(
      (onChange) => {
        listeners.add(onChange)
        return () => listeners.delete(onChange)
      },
      () => value,
    )
  return { open: (next: T) => set(next), close: () => set(null), get: () => value, watched: () => listeners.size > 0, use }
}

/** The Dispatch sheet of a Workflow on a Task. */
export type SheetTarget = {
  taskId: number
  taskTitle: string
  workflowId: string
  /** Set where `▷ Run` opened it: the Track and its source, shown before you confirm. */
  why?: string
}

const sheet = openState<SheetTarget>()
export const openDispatchSheet = sheet.open
export const closeDispatchSheet = sheet.close
export const useDispatchSheetTarget = sheet.use

/** The Project whose Track picks the Run page asked to show: the board opens its form. */
const trackPicks = openState<number>()
export const openProjectTrackPicks = trackPicks.open
export const useProjectTrackPicksTarget = trackPicks.use

/** The Project asked for, which is then no longer asked for; null where none is. */
export function takeProjectTrackPicks(): number | null {
  const projectId = trackPicks.get()
  trackPicks.close()
  return projectId
}

/**
 * The Project whose Draft a tapped Notification asked to have opened: the board shows its Edit
 * project, whose form opens it. Each asking is an object of its own, so that a second tap is one.
 */
const projectDraft = openState<{ projectId: number }>()
export const openProjectDraft = (projectId: number) => projectDraft.open({ projectId })
export const closeProjectDraft = projectDraft.close
export const useProjectDraftTarget = projectDraft.use
/** Whether the app's page that answers this is on screen; a Terminal's or a Run's own is not it. */
export const isProjectDraftWatched = projectDraft.watched

/** Whether this asking is still to be answered; true once. */
export function takeProjectDraft(target: { projectId: number }): boolean {
  if (projectDraft.get() !== target) return false
  projectDraft.close()
  return true
}

/** The Run children dialog of a Parent Task. */
export type RunChildrenTarget = { taskId: number; taskTitle: string }

const runChildren = openState<RunChildrenTarget>()
export const openRunChildren = runChildren.open
export const closeRunChildren = runChildren.close
export const useRunChildrenTarget = runChildren.use

/** The Run Next dialog of a Project's Next Column. */
export type RunNextTarget = { projectId: number }

const runNext = openState<RunNextTarget>()
export const openRunNext = runNext.open
export const closeRunNext = runNext.close
export const useRunNextTarget = runNext.use
