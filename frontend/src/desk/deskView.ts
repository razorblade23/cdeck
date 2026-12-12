import type { components } from '../api/schema'
import { queuedShort, runListLabel } from '../workflows/runView.ts'

/** An item of Needs you as the server lists it: it alone decides what needs you. */
export type NeedsYouRun = components['schemas']['NeedsYouRun']
export type NeedsYouSession = components['schemas']['NeedsYouSession']
export type NeedsYouItem = NeedsYouRun | NeedsYouSession
export type InProgressRun = components['schemas']['InProgressRun']
export type ToReviewRun = components['schemas']['ToReviewRun']
export type ChildRunItem = components['schemas']['ChildRunItem']
export type DeskData = components['schemas']['DeskRead']

/** All three sections for one Project, or for all of them for no Project (`null`). */
export function filterDesk(desk: DeskData, projectId: number | null): DeskData {
  return {
    needs_you: filterByProject(desk.needs_you, projectId),
    in_progress: filterByProject(desk.in_progress, projectId),
    to_review: filterByProject(desk.to_review, projectId),
  }
}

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

/** A Child Run nested under its Parent Run's row. */
export type ChildRow = Pick<DeskRow, 'key' | 'taskTitle' | 'stateLabel' | 'details' | 'opens'>
export type RunRow = DeskRow & { children: ChildRow[] }

function childRows(children: ChildRunItem[]): ChildRow[] {
  return children.map((child) => ({
    key: `run-${child.run_id}`,
    taskTitle: child.task_title,
    stateLabel: runListLabel(child.state),
    details: child.step_key ? [`Step ${child.step_key}`] : [],
    opens: { to: 'run', runId: child.run_id },
  }))
}

function runDetails(item: InProgressRun | ToReviewRun) {
  const details = []
  if (item.track) details.push(`${item.track} Track`)
  if (item.step_key) details.push(`Step ${item.step_key}`)
  return details
}

/** Rows of In progress: a Queued one says what it waits for. */
export function inProgressRows(items: InProgressRun[]): RunRow[] {
  return items.map((item) => {
    const details = runDetails(item)
    const why = item.state === 'queued' ? queuedShort(item.queued_for) : null
    if (why) details.push(why)
    return {
      key: `run-${item.run_id}`,
      taskTitle: item.task_title,
      projectName: item.project_name,
      stateLabel: runListLabel(item.state),
      details,
      opens: { to: 'run', runId: item.run_id },
      children: childRows(item.children),
    }
  })
}

/** Rows of To review: each says whether a Pull request is open. */
export function toReviewRows(items: ToReviewRun[]): RunRow[] {
  return items.map((item) => {
    const details = runDetails(item)
    if (item.pull_request_url) details.push('Pull request open')
    return {
      key: `run-${item.run_id}`,
      taskTitle: item.task_title,
      projectName: item.project_name,
      stateLabel: runListLabel(item.state),
      details,
      opens: { to: 'run', runId: item.run_id },
      children: childRows(item.children),
    }
  })
}

/** Whether a row opens the Run with this id, as the one shown in the middle pane does. */
export function opensRun(opens: DeskRow['opens'], runId: number | null): boolean {
  return opens.to === 'run' && opens.runId === runId
}
