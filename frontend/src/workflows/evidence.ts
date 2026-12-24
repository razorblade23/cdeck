import type { Evidence, Run, RunAttempt, RunStep } from './api'
import { planLimitLines } from './attemptLines.ts'
import { askingDock } from './askingDock.ts'
import { stepFailure } from './failureDock.ts'
import { gateDock, type TrackChangeView } from './gateDock.ts'

/** What the Run page's evidence is chosen from: the Run, as it is read. */
export type EvidenceRun = Pick<Run, 'state' | 'issue_number' | 'reached_file_changing_step' | 'asking'> & {
  gate: Parameters<typeof gateDock>[0]['gate']
  steps: (Pick<RunStep, 'key' | 'type' | 'state'> &
    Partial<Pick<RunStep, 'output' | 'failure_reason' | 'failure_message'>> & {
      attempts: (Pick<RunAttempt, 'number' | 'limits'> &
        Partial<Pick<RunAttempt, 'agent' | 'reset' | 'answer' | 'plan_limits'>>)[]
    })[]
}

/** One part of the evidence section. Those without data are read where they are shown. */
export type EvidenceSection =
  | { kind: 'diff' }
  | { kind: 'pull-request' }
  | { kind: 'issue' }
  | { kind: 'summary'; text: string }
  | { kind: 'plan-limits'; lines: string[] }
  | { kind: 'questions'; text: string }
  | { kind: 'delegations'; items: NonNullable<ReturnType<typeof gateDock>>['delegations'] }
  | { kind: 'track-change'; view: TrackChangeView }
  | { kind: 'failure'; reason: string }
  | { kind: 'limits'; text: string }

const AGENT_TYPES = ['agent', 'model']

/** The `summary` of the latest Agent step's output that gave one as text. */
function latestSummary(steps: EvidenceRun['steps']): string | null {
  const summaries = steps.map((s) => {
    const summary = AGENT_TYPES.includes(s.type)
      ? (s.output as { summary?: unknown } | null | undefined)?.summary
      : null
    return typeof summary === 'string' ? summary.trim() : ''
  })
  return summaries.findLast((summary) => summary !== '') ?? null
}

/** The Plan limit lines of the latest Attempt that read any. */
function latestPlanLimits(steps: EvidenceRun['steps']): string[] {
  const attempts = steps.flatMap((s) => s.attempts)
  for (const attempt of attempts.reverse()) {
    const lines = planLimitLines(attempt.plan_limits)
    if (lines.length > 0) return lines
  }
  return []
}

/**
 * What the evidence section holds, in order: cdeck chooses it by what the Run is, not the
 * Workflow file. At a Gate it is the Delegate list or the Track change, the spec and Comments,
 * and Plan limit readings. Asking is the questions and the Issue text. Failed is the reason and
 * the limits (Retry and Accept are pinned below). Any other Run that changed files has its diff,
 * latest summary, Plan limit readings and Pull request. There are no CI checks or acceptance
 * criteria.
 */
export function evidenceSections(run: EvidenceRun): EvidenceSection[] {
  const spec: EvidenceSection[] = run.issue_number !== null ? [{ kind: 'issue' }] : []
  const planLimits = latestPlanLimits(run.steps)
  const limits: EvidenceSection[] = planLimits.length
    ? [{ kind: 'plan-limits', lines: planLimits }]
    : []
  const gate = gateDock(run)
  if (gate) {
    const first: EvidenceSection[] = gate.trackChange
      ? [{ kind: 'track-change', view: gate.trackChange }]
      : gate.delegations.length > 0
        ? [{ kind: 'delegations', items: gate.delegations }]
        : []
    return [...first, ...spec, ...limits]
  }
  const asking = askingDock(run)
  if (asking) return [{ kind: 'questions', text: asking.questions }, ...spec]
  // A Cancelled Run keeps the evidence of the work it did: its reason is in the dock.
  // Whether a Retry is offered does not matter: a Failed Run shows why, and the limits it ran under.
  const ended = run.state === 'failed' ? run.steps.findLast((s) => s.state === 'failed') : undefined
  if (ended) {
    const reason: EvidenceSection = { kind: 'failure', reason: stepFailure(ended).reason }
    const last = ended.attempts.at(-1)
    if (!last) return [reason]
    const limits = last.answer == null ? last.limits : {}
    const set = (['minutes', 'usd', 'turns', 'tokens'] as const).filter(
      (name) => typeof limits[name] === 'number',
    )
    return [
      reason,
      {
        kind: 'limits',
        text: set.length ? set.map((name) => `${name} ${limits[name]}`).join(' · ') : 'No limits set.',
      },
    ]
  }
  if (!run.reached_file_changing_step) return []
  const summary = latestSummary(run.steps)
  return [
    { kind: 'diff' },
    ...(summary ? [{ kind: 'summary', text: summary } as const] : []),
    ...limits,
    { kind: 'pull-request' },
  ]
}

/** The files of the diff, each with its lines, and the total, as text. */
export function diffRows(evidence: Evidence) {
  const lines = (added: number, removed: number) => `+${added} −${removed}`
  const count = evidence.files.length
  return {
    files: evidence.files.map((f) => ({ path: f.path, text: lines(f.added, f.removed) })),
    total:
      count === 0
        ? 'No files changed.'
        : `${count} ${count === 1 ? 'file' : 'files'} changed, ${lines(evidence.added, evidence.removed)}`,
  }
}

/**
 * The Tasks whose branch conflicts with the Run's, one line each, and the sentence saying the
 * check could not be made, if it was not. A line links to the Task's latest Run when it has one.
 * Nothing at all when there is no conflict and no sentence.
 */
export function conflictRows(
  evidence: Pick<Evidence, 'conflicts' | 'conflicts_unchecked'>,
) {
  return {
    lines: evidence.conflicts.map((c) => ({
      taskId: c.task_id,
      runId: c.run_id,
      text: `Conflicts with ${c.issue_number !== null ? `#${c.issue_number} ` : ''}${c.title}`,
      files: c.files,
    })),
    unchecked: evidence.conflicts_unchecked,
  }
}
