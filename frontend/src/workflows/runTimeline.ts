import { activityLine, type ActivityLine } from './attemptLines.ts'
import { formatDuration } from './runSummary.ts'
import {
  reachedSteps,
  stepsNotReached,
  type OutlineRow,
  type OutlineSource,
} from './stepLines.ts'
import { runStateLabel, type RunState } from './runStates.ts'

type ChildSource = {
  run_id: number
  task_title: string
  state: RunState
  base: string | null
  created_at: string
  finished_at: string | null
}

type TimelineSource = {
  steps: {
    key: string
    type: string
    state: string
    attempts?: { state: string; activity_line?: string | null; activity_at?: string | null }[]
  }[]
  outline: OutlineSource[]
  children: ChildSource[]
}

/** A Child Run under its Delegate step: its Task, its state, where its branch starts and its time. */
export type ChildLine = {
  runId: number
  title: string
  state: string
  base: string
  time: string
}

export type TimelineRow = {
  key: string
  type: string
  state: string
  /** The running Step is open, with its live activity and the Steering composer. */
  expanded: boolean
  /** Of the running Agent step: what it is doing, shown above its live log; else null. */
  activity: ActivityLine | null
  children: ChildLine[]
}

/** Server times carry no zone and are UTC. */
const utc = (time: string) => Date.parse(/(Z|[+-]\d\d:\d\d)$/.test(time) ? time : `${time}Z`)

export function childLine(child: ChildSource, now: number): ChildLine {
  return {
    runId: child.run_id,
    title: child.task_title,
    state: runStateLabel(child.state),
    base: child.base
      ? `builds on ${child.base.slice(0, 7)}`
      : child.state === 'queued'
        ? 'base set when it starts'
        : 'starts from the default branch',
    time:
      child.state === 'queued'
        ? 'not started'
        : formatDuration(Math.max(0, (child.finished_at ? utc(child.finished_at) : now) - utc(child.created_at))),
  }
}

/**
 * The Run as a vertical timeline: a row for each Step it reached, the running one expanded, the
 * Child Runs under their Delegate step, and the Steps not reached only when asked for.
 */
export function runTimeline(
  run: TimelineSource,
  showUnreached: boolean,
  now: number,
): { rows: TimelineRow[]; unreached: OutlineRow[]; hasUnreached: boolean } {
  const children = run.children.map((child) => childLine(child, now))
  const delegate = run.steps.find((step) => step.type === 'delegate')?.key
  const unreached = stepsNotReached(run.steps, run.outline)
  return {
    rows: reachedSteps(run.steps).map((step) => ({
      key: step.key,
      type: step.type,
      state: step.state,
      expanded: step.state === 'running',
      activity:
        step.state === 'running' &&
        (step.type === 'agent' ||
          step.type === 'combine' ||
          step.type === 'merge' ||
          step.type === 'blockers')
          ? activityLine(step.attempts?.find((a) => a.state === 'running'), now)
          : null,
      children: step.key === delegate ? children : [],
    })),
    unreached: showUnreached ? unreached : [],
    hasUnreached: unreached.length > 0,
  }
}

export const gateCountText = (count: number) =>
  count === 0 ? 'no Gates' : count === 1 ? '1 Gate' : `${count} Gates`

/** The header's Workflow: its name and how many Gates it has. */
export const workflowHeader = (run: { workflow_name: string; gate_count: number }) =>
  `${run.workflow_name} · ${gateCountText(run.gate_count)}`
