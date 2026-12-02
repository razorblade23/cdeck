/** What the Runs tab shows of a Project's Runs, as pure functions. */

import { duration } from '../duration.ts'
import { queuedReason, runStateLabel } from './runView.ts'

/** A Run as the server lists a Project's Runs. */
export type ProjectRunSource = {
  run_id: number
  task_id: number
  task_title: string
  workflow_name: string
  state: string
  step_key: string | null
  created_at: string
  finished_at: string | null
  queued_for?: string | null
  queued_reset?: string | null
  queue_position?: number | null
}

export type RunRow = {
  runId: number
  taskTitle: string
  workflowName: string
  /** The Step it has reached last. */
  stepKey: string | null
  state: string
  stateLabel: string
  /** The time it has taken: so far for an unfinished Run, in all for a finished one. */
  elapsed: string
  /** Of a Queued Run, its place in the Queue, from 1. */
  queuePosition: number | null
  /** Of a Queued Run, why it waits, with when a Plan limit resets. */
  waiting: string | null
}

export type RunGroup = {
  key: 'at_gate' | 'running' | 'queued' | 'finished'
  title: string
  rows: RunRow[]
}

const GROUPS: { key: RunGroup['key']; title: string; states: string[] }[] = [
  { key: 'at_gate', title: 'At a Gate', states: ['at_gate'] },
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
  /** What holds it, in few words; null where none was recorded. */
  heldBy: string | null
  /** When the Plan limits that hold it reset; null where it isn't held by them or none is known. */
  resetAt: string | null
  /** How long it has waited. */
  waited: string
}

const HELD_BY: Record<string, string> = {
  cap: 'Agent step limit',
  session: 'Session open',
  worktree: 'Worktree being made',
  plan_limit: 'Plan limits',
}

/**
 * The Queue: the Queued Runs in the order they will run. That order is the server's
 * `queue_position`, the one source of it; it is only read here, never worked out.
 */
export function queueRows(
  runs: ProjectRunSource[] | undefined,
  now: number = Date.now(),
  formatTime: (utc: string) => string = (utc) => new Date(utc).toLocaleString(),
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
      heldBy: (run.queued_for && HELD_BY[run.queued_for]) || null,
      resetAt:
        run.queued_for === 'plan_limit' && run.queued_reset ? formatTime(run.queued_reset) : null,
      waited: duration(now - Date.parse(run.created_at)),
    }))
}

/** One Run as a row; `now` is the time in ms, for a Run still going. */
export function runRow(
  run: ProjectRunSource,
  now: number,
  formatTime?: (utc: string) => string,
): RunRow {
  const end = run.finished_at === null ? now : Date.parse(run.finished_at)
  return {
    runId: run.run_id,
    taskTitle: run.task_title,
    workflowName: run.workflow_name,
    stepKey: run.step_key,
    state: run.state,
    stateLabel: runStateLabel(run.state),
    elapsed: duration(end - Date.parse(run.created_at)),
    queuePosition: run.queue_position ?? null,
    waiting: queuedReason(run, formatTime),
  }
}

/**
 * The Runs in groups, in the order of the tab: At a Gate, Running, Queued, then finished. A group
 * with none is left out. The server's order holds within a group, which for the Queued is the
 * order they will run; here it is kept by position, in case the list comes in another.
 */
export function groupRuns(
  runs: ProjectRunSource[] | undefined,
  now: number = Date.now(),
  formatTime?: (utc: string) => string,
): RunGroup[] {
  if (!runs) return []
  return GROUPS.map(({ key, title, states }) => {
    const mine = runs.filter((run) => states.includes(run.state))
    if (key === 'queued') mine.sort((a, b) => (a.queue_position ?? 0) - (b.queue_position ?? 0))
    return { key, title, rows: mine.map((run) => runRow(run, now, formatTime)) }
  }).filter((group) => group.rows.length > 0)
}
