import { activityLine, type ActivityLine } from './attemptLines.ts'
import { formatDuration } from './runSummary.ts'
import {
  reachedSteps,
  stepsNotReached,
  type OutlineRow,
  type OutlineSource,
} from './stepLines.ts'
import { passGroups, type PassEntry } from './repeatPasses.ts'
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
    pass_number?: number | null
    replaced?: boolean
    skip_reason?: string | null
    max_passes?: number | null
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

/** A Pass of a Repeat step: its heading and its Steps, each a row of the Run or one still to come. */
export type PassView = {
  number: number
  heading: string
  open: boolean
  entries: ({ kind: 'step'; index: number; row: TimelineRow } | Exclude<PassEntry, { kind: 'step' }>)[]
}

export type TimelineRow = {
  /** Where the Step is in the Run's Steps. */
  index: number
  key: string
  type: string
  state: string
  /** The running Step is open, with its live activity and the Steering composer. */
  expanded: boolean
  /** Of the running Agent step: what it is doing, shown above its live log; else null. */
  activity: ActivityLine | null
  children: ChildLine[]
  /** Of a Repeat step: its Passes, oldest first; empty for any other Step. */
  passes: PassView[]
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
  // The Steps of a Repeat's body are rows of their Pass, not of the Run's own list.
  const own = run.steps.filter((step) => step.pass_number == null)
  const inBody = new Set(run.steps.filter((step) => step.pass_number != null).map((s) => s.key))
  const unreached = stepsNotReached(
    own.filter((step) => !step.replaced),
    run.outline,
  ).filter((row) => !inBody.has(row.key))
  const rowOf = (step: TimelineSource['steps'][number]): TimelineRow => {
    const index = run.steps.indexOf(step)
    return {
      index,
      key: step.key,
      type: step.type,
      state: step.state,
      expanded: step.state === 'running',
      activity:
        step.state === 'running' &&
        (step.type === 'agent' ||
          step.type === 'combine' ||
          step.type === 'merge' ||
          step.type === 'blockers' ||
          step.type === 'resolve')
          ? activityLine(step.attempts?.find((a) => a.state === 'running'), now)
          : null,
      children: step.key === delegate ? children : [],
      passes:
        step.type === 'repeat'
          ? passGroups(run.steps, index, run.outline).map((group) => ({
              ...group,
              entries: group.entries.map((entry) =>
                entry.kind === 'step' ? { ...entry, row: rowOf(run.steps[entry.index]) } : entry,
              ),
            }))
          : [],
    }
  }
  return {
    rows: reachedSteps(own).map(rowOf),
    unreached: showUnreached ? unreached : [],
    hasUnreached: unreached.length > 0,
  }
}

export const gateCountText = (count: number) =>
  count === 0 ? 'no Gates' : count === 1 ? '1 Gate' : `${count} Gates`

/** The header's Workflow: its name and how many Gates it has. */
export const workflowHeader = (run: { workflow_name: string; gate_count: number }) =>
  `${run.workflow_name} · ${gateCountText(run.gate_count)}`
