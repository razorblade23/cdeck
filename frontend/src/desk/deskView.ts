import type { components } from '../api/schema'
import { activityLine, queuedShort, runListLabel, type ActivityLine } from '../workflows/runView.ts'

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

/**
 * How a row's state is coloured, as the Board's Card colours a Run: `failed` and `gate` need you,
 * `active` is working, `done` is finished or ready, and `quiet` is waiting its turn.
 */
export type RowTone = 'failed' | 'gate' | 'active' | 'done' | 'quiet'

const RUN_TONES: Record<string, RowTone> = {
  failed: 'failed',
  cancelled: 'failed',
  at_gate: 'gate',
  asking: 'gate',
  running: 'active',
  at_join: 'active',
  completed: 'done',
  queued: 'quiet',
}

/** The tone of a Run's state. */
export const runTone = (state: string): RowTone => RUN_TONES[state] ?? 'quiet'

const SESSION_TONES: Record<NeedsYouSession['session_state'], RowTone> = {
  needs_input: 'gate',
  ready: 'done',
  working: 'active',
}

/** A Child Run nested under its Parent Run's row. */
export type ChildRow = {
  key: string
  taskTitle: string
  stateLabel: string
  tone: RowTone
  details: string[]
  opens: { to: 'run'; runId: number }
}

/** What a row of the Desk shows, and what choosing it opens. */
export type DeskRow = {
  /** Unique across the whole Desk: a Run listed in two sections has a key in each. */
  key: string
  taskTitle: string
  projectId: number
  projectName: string
  /** The state: the Run's, or the Session's. */
  stateLabel: string
  tone: RowTone
  /** The rest of the line: Track, current Step, Parent. Empty for a Session. */
  details: string[]
  opens: { to: 'run'; runId: number } | { to: 'terminal'; taskId: number }
  /** The Child Runs of a Parent Run's row. */
  children: ChildRow[]
  /** Of an In progress Run: what its running Agent step is doing; else null. */
  activity: ActivityLine | null
}

/** The sections of the Desk, which scope the keys of their rows. */
type Section = 'needs-you' | 'in-progress' | 'to-review'

const rowKey = (section: Section, runId: number) => `${section}-run-${runId}`

function childRows(parentKey: string, children: ChildRunItem[]): ChildRow[] {
  return children.map((child) => ({
    key: `${parentKey}/run-${child.run_id}`,
    taskTitle: child.task_title,
    stateLabel: runListLabel(child.state),
    tone: runTone(child.state),
    details: child.step_key ? [`Step ${child.step_key}`] : [],
    opens: { to: 'run', runId: child.run_id },
  }))
}

function runDetails(item: {
  track: string | null
  step_key: string | null
  track_from?: string | null
  track_to?: string | null
}) {
  const details = []
  if (item.track_to) {
    // A Track change waiting on you shows the Track it would leave and the one it would move to.
    details.push(`${item.track_from ?? 'untriaged'} → ${item.track_to} Track`)
  } else if (item.track) {
    details.push(`${item.track} Track`)
  }
  if (item.step_key) details.push(`Step ${item.step_key}`)
  return details
}

/** A row of a Run item of any section, with the details it is given. */
function runRow(
  section: Section,
  item: NeedsYouRun | InProgressRun | ToReviewRun,
  details: string[],
): DeskRow {
  const key = rowKey(section, item.run_id)
  return {
    key,
    taskTitle: item.task_title,
    projectId: item.project_id,
    projectName: item.project_name,
    stateLabel: runListLabel(item.state),
    tone: runTone(item.state),
    details,
    opens: { to: 'run', runId: item.run_id } as const,
    children: childRows(key, item.children),
    activity: null,
  }
}

export function deskRows(items: NeedsYouItem[]): DeskRow[] {
  return items.map((item): DeskRow => {
    if (item.kind === 'session') {
      return {
        key: `needs-you-session-${item.task_id}`,
        taskTitle: item.task_title,
        projectId: item.project_id,
        projectName: item.project_name,
        stateLabel: `Session: ${SESSION_LABELS[item.session_state]}`,
        tone: SESSION_TONES[item.session_state],
        details: [],
        opens: { to: 'terminal', taskId: item.task_id },
        children: [],
        activity: null,
      }
    }
    const details = runDetails(item)
    if (item.parent_run_id !== null) {
      details.push(`Child of ${item.parent_task_title ?? `Run ${item.parent_run_id}`}`)
    }
    const row = runRow('needs-you', item, details)
    return item.has_questions ? { ...row, stateLabel: 'Has questions' } : row
  })
}

/**
 * Rows of In progress: a Queued one says what it waits for, and one whose Agent step has an
 * Activity line shows it.
 */
export function inProgressRows(items: InProgressRun[], now: number = Date.now()): DeskRow[] {
  return items.map((item) => {
    const details = runDetails(item)
    const why = item.state === 'queued' ? queuedShort(item.queued_for) : null
    if (why) details.push(why)
    const row = runRow('in-progress', item, details)
    const line = activityLine(
      item.activity_line
        ? { state: 'running', activity_line: item.activity_line, activity_at: item.activity_at }
        : undefined,
      now,
    )
    return { ...row, activity: line }
  })
}

/** Rows of To review: each says whether a Pull request is open. */
export function toReviewRows(items: ToReviewRun[]): DeskRow[] {
  return items.map((item) => {
    const details = runDetails(item)
    if (item.pull_request_url) details.push('Pull request open')
    return runRow('to-review', item, details)
  })
}

/** What the selection moves through: every row in the order shown, a Child Run after its Parent. */
export function selectableRows(sections: DeskRow[][]): { key: string; opens: DeskRow['opens'] }[] {
  return sections.flatMap((rows) => rows.flatMap((row) => [row, ...row.children]))
}

/** Whether a row opens the Run with this id, as the one shown in the middle pane does. */
export function opensRun(opens: DeskRow['opens'], runId: number | null): boolean {
  return opens.to === 'run' && opens.runId === runId
}
