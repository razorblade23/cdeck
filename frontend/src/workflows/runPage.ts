/** What the Run page's header, notes and dock say of a Run: one pure model, computed once. */
import type { Models } from '../tasks/modelChoices.ts'
import { runModelLine } from '../tasks/modelChoices.ts'
import type { Run } from './api.ts'
import { askingDock, type AskingDock } from './askingDock.ts'
import { failureDock, type FailureDock } from './failureDock.ts'
import { gateDock, type GateDock } from './gateDock.ts'
import { failedWithEndedParent, cancelledNote, queuedReason, usd } from './runSummary.ts'
import { isUnfinished, runStateLabel, type RunState } from './runStates.ts'
import { workflowHeader } from './runTimeline.ts'
import { runTrackParts } from './trackRun.ts'

/** The dock pinned at the bottom of the page; at most one applies to a Run. */
type PageDock =
  | ({ kind: 'failure' } & FailureDock)
  | ({ kind: 'gate' } & GateDock)
  | ({ kind: 'asking' } & AskingDock)

export type RunPage = {
  header: {
    taskTitle: string
    /** The Workflow and how many Gates it has. */
    workflow: string
    state: RunState
    stateLabel: string
    track: ReturnType<typeof runTrackParts>
    /** Whether **Cancel Run** is offered: the Run is unfinished. */
    cancellable: boolean
    /** What the user is asked before the Run is Cancelled. */
    cancelQuestion: string
  }
  notes: {
    review: string | null
    /** Who Cancelled the Run, and the Parent Run it was Cancelled with; null where the dock says it. */
    cancelled: { text: string; parentRunId: number | null } | null
    queued: string | null
    model: string | null
    totalCost: string | null
  }
  dock: PageDock | null
  /**
   * What waits for you, while there is a dock: the name of its tab in the phone layout, and a key
   * that stays the same as the Run is read again and differs for the next thing to wait.
   */
  waits: { label: string; key: string } | null
}

/** What the Run page says of `run`; `models` is what the model line names the Run's model from. */
export function runPage(run: Run, { models }: { models: Models | undefined }): RunPage {
  const dock = pageDock(run)
  const note = dock?.kind === 'failure' ? null : cancelledNote(run)
  return {
    header: {
      taskTitle: run.task_title,
      workflow: workflowHeader(run),
      state: run.state,
      stateLabel: runStateLabel(run.state),
      track: runTrackParts(run),
      cancellable: isUnfinished(run.state),
      cancelQuestion: cancelQuestion(run),
    },
    notes: {
      review: reviewNotice(run),
      cancelled: note === null ? null : { text: note, parentRunId: cancelledWithParent(run) },
      queued: queuedReason(run),
      model: runModelLine(models, run.model, run.model_agent),
      totalCost: totalCost(run.steps),
    },
    dock,
    waits: dock && { label: waitsLabel(dock), key: waitsKey(run, dock) },
  }
}

function waitsLabel(dock: PageDock): string {
  if (dock.kind === 'failure') return dock.outcome
  return dock.kind === 'gate' ? 'Gate' : 'Questions'
}

/** The same Gate may wait again in another Pass, and the same Step fail again after a Retry. */
function waitsKey(run: Run, dock: PageDock): string {
  if (dock.kind === 'asking') return `asking:${dock.attemptId}`
  const state = dock.kind === 'gate' ? 'waiting' : run.state
  const step = run.steps.findLast((s) => s.key === dock.stepKey && s.state === state)
  if (dock.kind === 'gate') return `gate:${step?.id ?? dock.stepKey}`
  return `failure:${step?.id ?? dock.stepKey}:${step?.attempts.length ?? 0}:${step?.finished_at ?? ''}`
}

function pageDock(run: Run): PageDock | null {
  const failure = failureDock(run)
  if (failure) return { kind: 'failure', ...failure }
  const gate = gateDock(run)
  if (gate) return { kind: 'gate', ...gate }
  const asking = askingDock(run)
  if (asking) return { kind: 'asking', ...asking }
  return null
}

/** What the user is asked before a Run is Cancelled. */
function cancelQuestion(run: Run): string {
  const unfinished = run.children.filter((c) => isUnfinished(c.state)).length
  const also =
    unfinished > 0
      ? ` Its ${unfinished} unfinished Child ${unfinished === 1 ? 'Run is' : 'Runs are'} cancelled too.`
      : ''
  return (
    `Cancel the Run of ${run.workflow_name} on “${run.task_title}”? Its Agent step is stopped, ` +
    `and what it had done stays as it is.${also}`
  )
}

/**
 * The Parent Run a Child Run was Cancelled with, or a Failed Child Run's Parent that has ended;
 * null for any other Run. Such a Child Run has no Retry of its own.
 */
function cancelledWithParent(run: Run): number | null {
  if (!failedWithEndedParent(run) && (run.state !== 'cancelled' || run.cancelled_by !== 'parent_cancelled'))
    return null
  return run.parent?.run_id ?? null
}

/** The notice for a Run that reached a step that changes files, or null for one that did not. */
function reviewNotice(run: Run): string | null {
  return run.reached_file_changing_step
    ? "Review this Run's code like a stranger's pull request: an Agent that read an Issue wrote it."
    : null
}

/**
 * The estimated cost of a Run over every Attempt of its Steps; null where there are none. Where
 * some cost isn't known the sum is only a minimum, and says why: an Attempt is still running, so
 * its cost isn't due yet, or it ended without one being reported. An Attempt on a local Backend
 * costs none, which is not unknown.
 */
function totalCost(steps: Run['steps']): string | null {
  const all = steps.flatMap((step) => step.attempts)
  if (all.length === 0) return null
  // An Agent that counts tokens reports no cost at all, which is not unknown, and never $0.
  const unreportedAgent = all.filter((a) => !a.backend && typeof a.token_limit === 'number')
  const notReported = unreportedAgent.length > 0 ? ' · Codex cost not reported' : ''
  const attempts = all.filter((a) => !a.backend && typeof a.token_limit !== 'number')
  if (attempts.length === 0) {
    return unreportedAgent.length > 0 ? 'Total cost not reported' : 'Total cost none (local)'
  }
  const known = attempts.flatMap((a) => (a.cost_usd === null ? [] : [a.cost_usd]))
  if (known.length === 0) return `Total cost unknown${notReported}`
  const sum = `${usd(known.reduce((total, cost) => total + cost, 0))} (estimate)`
  const unreported = attempts.filter((a) => a.cost_usd === null)
  if (unreported.length === 0) return `Total cost ${sum}${notReported}`
  const running = unreported.filter((a) => a.state === 'running').length
  const ended = unreported.length - running
  return (
    [
      `At least ${sum}`,
      ended > 0 &&
        (ended === 1 ? "1 Attempt's cost unknown" : `${ended} Attempts' costs unknown`),
      running > 0 && `${running} ${running === 1 ? 'Attempt' : 'Attempts'} still running`,
    ]
      .filter(Boolean)
      .join(' · ') + notReported
  )
}
