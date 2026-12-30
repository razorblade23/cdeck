/** What the pinned dock of a Failed or Cancelled Run shows, and what its Retry sends. */
import type { components } from '../api/schema'
import { reasonWords } from './attemptLines.ts'
import { cancelledNote } from './runSummary.ts'
import type { RunState } from './runStates.ts'

type DockStep = {
  key: string
  type: string
  state: string
  output?: unknown
  failure_reason?: string | null
  failure_message?: string | null
  attempts: {
    number: number
    agent?: string
    limits: { [key: string]: unknown }
    reset?: string | null
    answer?: string | null
  }[]
}

/**
 * What the pinned dock of a Failed or Cancelled Run shows. The fields are the limits as text to
 * edit.
 */
export type FailureDock = {
  /** How the Run ended, in words. */
  outcome: 'Failed' | 'Cancelled'
  stepKey: string
  /** The Step the Retry carries on from: where the Run ended, or an earlier one it goes back to. */
  fromKey: string
  /** What the Retry does about a branch that moved since the tests; null where it did not. */
  note: string | null
  reason: string
  /** When the Plan limit that stopped the Step resets, as UTC text; null for any other failure. */
  planLimitReset: string | null
  /** Which of the fields the Step's Agent takes, in order. */
  names: (keyof LimitFields)[]
  fields: LimitFields
}

export type RaisedLimits = { minutes?: number; usd?: number; turns?: number; tokens?: number }

export type LimitFields = { minutes: string; usd: string; turns: string; tokens: string }

const asField = (value: unknown) => (typeof value === 'number' ? String(value) : '')

/**
 * What a Failed Step says of why: its Plan-limit reset text, its failure message or the words of
 * its reason. Shared by the dock and the evidence; `planLimitReset` is null for any other failure.
 */
export function stepFailure(step: DockStep): { reason: string; planLimitReset: string | null } {
  const stopped = step.failure_reason === 'stopped_by_plan_limit'
  const planLimitReset = stopped ? (step.attempts.at(-1)?.reset ?? null) : null
  const reason = stopped
    ? `Stopped by Plan limit. ${
        planLimitReset
          ? `The limit resets ${new Date(planLimitReset).toLocaleString()}.`
          : 'When the limit resets is not known.'
      }`
    : step.failure_message || (step.failure_reason ? reasonWords(step.failure_reason) : 'The Run failed.')
  return { reason, planLimitReset }
}

/**
 * What is pinned at the bottom of the Run page of a Run whose Retry the backend offers: the
 * reason (for a Cancelled one, who cancelled it), the Step to Retry from, the one where it ended
 * unless the backend goes back to an earlier one, and the limits its last Attempt ran under, to
 * raise. Null for any Run it does not offer a Retry
 * of (a refusal shows no dock); whether it is offered is the backend's to say (`run.retry`), and
 * this only formats it. A Step that has no Attempt (a Gate, a Condition, a Notify or an Issue
 * step, or an Agent step that never began) has no limits to raise: the backend's `limit_names` is
 * empty for it. One whose Answer began none has no limits to start from: its `base_limits` is.
 */
export function failureDock(run: {
  state: RunState
  cancelled_by: string | null
  dropped_blocker_id?: number | null
  dropped_blocker_number?: number | null
  dropped_blocker_title?: string | null
  parent?: { run_id: number; state: RunState } | null
  steps: DockStep[]
  retry: components['schemas']['RunRead']['retry']
}): FailureDock | null {
  const retry = run.retry
  if (!retry.offered) return null
  const step = run.steps.findLast((s) => s.key === retry.step_key && s.state === run.state)
  if (!step) return null
  const last = retry.base_limits
  const { reason: failure, planLimitReset } = stepFailure(step)
  return {
    outcome: run.state === 'failed' ? 'Failed' : 'Cancelled',
    stepKey: step.key,
    fromKey: retry.from_key ?? step.key,
    note: retry.note ?? null,
    reason: cancelledNote(run) ?? failure,
    planLimitReset,
    names: retry.limit_names,
    fields: {
      minutes: asField(last.minutes),
      usd: asField(last.usd),
      turns: asField(last.turns),
      tokens: asField(last.tokens),
    },
  }
}

/**
 * The limits a Retry sends: only those the user changed from what the last Attempt had, each a
 * positive number, turns a whole one. Or the first thing wrong, in words.
 */
export function limitsToSend(
  fields: LimitFields,
  current: { [key: string]: unknown },
): { limits: RaisedLimits; error?: undefined } | { limits?: undefined; error: string } {
  const limits: RaisedLimits = {}
  for (const name of ['minutes', 'usd', 'turns', 'tokens'] as const) {
    const text = fields[name].trim()
    if (text === asField(current[name])) continue
    if (text === '') continue // a limit cannot be taken away, only raised
    const value = Number(text)
    const whole = name === 'turns' || name === 'tokens'
    if (!Number.isFinite(value) || value <= 0 || (whole && !Number.isInteger(value))) {
      return {
        error: whole ? `${name} must be a whole number above 0.` : `${name} must be a number above 0.`,
      }
    }
    limits[name] = value
  }
  return { limits }
}
