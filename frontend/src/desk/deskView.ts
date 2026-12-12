import type { components } from '../api/schema'
import { runListLabel } from '../workflows/runView.ts'

/** An item of Needs you as the server lists it: it alone decides what needs you. */
export type NeedsYouRun = components['schemas']['NeedsYouRun']
export type NeedsYouSession = components['schemas']['NeedsYouSession']
export type NeedsYouItem = NeedsYouRun | NeedsYouSession

/** The items of one Project, or all of them for no Project (`null`, the default). */
export function filterByProject<T extends { project_id: number }>(
  items: T[],
  projectId: number | null,
): T[] {
  return projectId === null ? items : items.filter((item) => item.project_id === projectId)
}

/**
 * The count on the Desk's nav item, or `null` at zero (or before the Desk is read), when there is
 * none. Counts items of all Projects, whichever the page is filtered to.
 */
export function deskNavCount(items: NeedsYouItem[] | undefined) {
  if (!items || items.length === 0) return null
  const n = items.length
  return { text: String(n), label: `${n} ${n === 1 ? 'item needs' : 'items need'} you` }
}

const SESSION_LABELS = { needs_input: 'Needs input', ready: 'Ready', working: 'Working' }

/** What a row of Needs you shows, and what choosing it opens. */
export type DeskRow = {
  key: string
  taskTitle: string
  projectName: string
  /** The state: the Run's, or the Session's. */
  stateLabel: string
  /** The rest of the line: Track, current Step, Parent. Empty for a Session. */
  details: string[]
  opens: { to: 'run'; runId: number } | { to: 'terminal'; taskId: number }
}

export function deskRows(items: NeedsYouItem[]): DeskRow[] {
  return items.map((item): DeskRow => {
    if (item.kind === 'session') {
      return {
        key: `session-${item.task_id}`,
        taskTitle: item.task_title,
        projectName: item.project_name,
        stateLabel: `Session: ${SESSION_LABELS[item.session_state]}`,
        details: [],
        opens: { to: 'terminal', taskId: item.task_id },
      }
    }
    const details = []
    if (item.track) details.push(`${item.track} Track`)
    if (item.step_key) details.push(`Step ${item.step_key}`)
    if (item.parent_run_id !== null) {
      details.push(`Child of ${item.parent_task_title ?? `Run ${item.parent_run_id}`}`)
    }
    return {
      key: `run-${item.run_id}`,
      taskTitle: item.task_title,
      projectName: item.project_name,
      stateLabel: runListLabel(item.state),
      details,
      opens: { to: 'run', runId: item.run_id },
    }
  })
}
