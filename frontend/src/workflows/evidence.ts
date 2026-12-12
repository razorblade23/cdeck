import {
  askingDock,
  failureDock,
  gateDock,
  planLimitLines,
  type DelegationSource,
  type TrackChangeSource,
  type TrackChangeView,
} from './runView.ts'

type EvidenceAttempt = {
  number: number
  agent?: string
  limits: { [key: string]: unknown }
  reset?: string | null
  answer?: string | null
  plan_limits?: Parameters<typeof planLimitLines>[0]
}

/** What the Run page's evidence is chosen from: the Run, as it is read. */
export type EvidenceRun = {
  state: string
  issue_number: number | null
  reached_file_changing_step: boolean
  gate: {
    step_key: string
    message: string
    answers: string[]
    delegations?: DelegationSource[]
    track_change?: TrackChangeSource | null
  } | null
  asking: { step_key: string; attempt_id: number; questions: string } | null
  steps: {
    key: string
    type: string
    state: string
    failure_reason?: string | null
    failure_message?: string | null
    output?: unknown
    attempts: EvidenceAttempt[]
  }[]
}

/** The diff stats and Pull request `GET /runs/{id}/evidence` gives. */
export type Evidence = {
  files: { path: string; added: number; removed: number }[]
  added: number
  removed: number
  pull_request_url: string | null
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

/** The `summary` of the latest Agent step's output, if it gave one as text. */
function latestSummary(steps: EvidenceRun['steps']): string | null {
  const last = steps.findLast((s) => AGENT_TYPES.includes(s.type) && s.output != null)
  const summary = (last?.output as { summary?: unknown } | undefined)?.summary
  return typeof summary === 'string' && summary.trim() ? summary.trim() : null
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
  const failed = failureDock(run)
  if (failed) {
    const set = failed.names.filter((name) => failed.fields[name] !== '')
    return [
      { kind: 'failure', reason: failed.reason },
      {
        kind: 'limits',
        text: set.length
          ? set.map((name) => `${name} ${failed.fields[name]}`).join(' · ')
          : 'No limits set.',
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
