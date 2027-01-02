/** What the Runs tab shows of a Project's Runs, as pure functions. */

import { duration } from '../duration.ts'
import { DEFAULT_PRIORITY, PRIORITY_WORDS, type Priority } from '../tasks/priority.ts'
import { queuedReason, type HeldTask } from './runSummary.ts'
import { runListLabel, type RunState } from './runStates.ts'

/** A Run as the server lists a Project's Runs. */
export type ProjectRunSource = {
  run_id: number
  task_id: number
  task_title: string
  workflow_name: string
  state: RunState
  priority: Priority
  step_key: string | null
  created_at: string
  finished_at: string | null
  queued_for?: string | null
  queued_reset?: string | null
  held_by?: readonly HeldTask[]
  queue_position?: number | null
}

export type RunRow = {
  runId: number
  taskTitle: string
  workflowName: string
  /** The Step it has reached last. */
  stepKey: string | null
  state: RunState
  stateLabel: string
  /** The time it has taken: so far for an unfinished Run, in all for a finished one. */
  elapsed: string
}

export type RunGroup = {
  key: 'at_gate' | 'asking' | 'at_join' | 'running' | 'queued' | 'finished'
  title: string
  rows: RunRow[]
}

const GROUPS: { key: RunGroup['key']; title: string; states: RunState[] }[] = [
  { key: 'at_gate', title: 'At a Gate', states: ['at_gate'] },
  { key: 'asking', title: 'Has questions', states: ['asking'] },
  { key: 'at_join', title: 'At a Join', states: ['at_join'] },
  { key: 'running', title: 'Running', states: ['running'] },
  { key: 'queued', title: 'Queued', states: ['queued'] },
  { key: 'finished', title: 'Finished', states: ['completed', 'failed', 'cancelled'] },
]

export type QueueRow = {
  runId: number
  taskTitle: string
  workflowName: string
  /** Its place in the Queue, from 1: the order the Runs will start. */
  position: number
  /** Its Priority in words, "High priority"; null where it is Normal. */
  priority: string | null
  /** Why it waits, as the Run page says it (with when a Plan limit resets); null if unrecorded. */
  reason: string | null
  /** How long it has waited. */
  waited: string
}

/**
 * The Queue: the Queued Runs in the order they will run. That order is the server's
 * `queue_position`, the one source of it; it is only read here, never worked out.
 */
export function queueRows(
  runs: ProjectRunSource[] | undefined,
  now: number = Date.now(),
  formatTime?: (utc: string) => string,
): QueueRow[] {
  if (!runs) return []
  return runs
    .filter((run) => run.state === 'queued')
    .sort((a, b) => (a.queue_position ?? 0) - (b.queue_position ?? 0))
    .map((run, index) => ({
      runId: run.run_id,
      taskTitle: run.task_title,
      workflowName: run.workflow_name,
      position: run.queue_position ?? index + 1,
      priority:
        run.priority === DEFAULT_PRIORITY ? null : `${PRIORITY_WORDS[run.priority]} priority`,
      reason: queuedReason(run, formatTime),
      waited: duration(now - Date.parse(run.created_at)),
    }))
}

/** One Run as a row; `now` is the time in ms, for a Run still going. */
export function runRow(
  run: ProjectRunSource,
  now: number,
): RunRow {
  const end = run.finished_at === null ? now : Date.parse(run.finished_at)
  return {
    runId: run.run_id,
    taskTitle: run.task_title,
    workflowName: run.workflow_name,
    stepKey: run.step_key,
    state: run.state,
    stateLabel: runListLabel(run.state),
    elapsed: duration(end - Date.parse(run.created_at)),
  }
}

/**
 * The Runs in groups, in the order of the tab: At a Gate, Has questions (Asking), At a Join,
 * Running, Queued, then finished. A group with none is left out. The server's order holds within a group,
 * which for the Queued is the order they will run; here it is kept by position, in case the list
 * comes in another.
 */
export function groupRuns(
  runs: ProjectRunSource[] | undefined,
  now: number = Date.now(),
): RunGroup[] {
  if (!runs) return []
  return GROUPS.map(({ key, title, states }) => {
    const mine = runs.filter((run) => states.includes(run.state))
    if (key === 'queued') mine.sort((a, b) => (a.queue_position ?? 0) - (b.queue_position ?? 0))
    return { key, title, rows: mine.map((run) => runRow(run, now)) }
  }).filter((group) => group.rows.length > 0)
}
