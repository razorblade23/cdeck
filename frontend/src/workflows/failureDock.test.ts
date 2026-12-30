import assert from 'node:assert/strict'
import { test } from 'node:test'
import type { Run, RunStep } from './api.ts'
import { reasonWords } from './attemptLines.ts'
import { failureDock, limitsToSend } from './failureDock.ts'
import { aRun, anAttempt, aStep } from './fixtures/run.ts'

type Retry = Run['retry']
type Limits = { [key: string]: unknown }

const REFUSED: Retry = { offered: false, refusal: { code: 'later_run', message: 'x' } }

/** A Failed Run whose Step `implement` ended it, offered a Retry from there with `limits`. */
const failedRun = (
  stepType = 'agent',
  limits: Limits = { minutes: 30, usd: 5, turns: null },
  stepOverrides: Partial<RunStep> = {},
): Run =>
  aRun({
    state: 'failed',
    retry: {
      offered: true,
      step_key: 'implement',
      base_limits: limits,
      limit_names: ['minutes', 'usd', 'turns'],
      brings_children: false,
    },
    steps: [
      aStep({ key: 'triage', state: 'succeeded' }),
      aStep({
        key: 'implement',
        type: stepType,
        state: 'failed',
        failure_reason: 'spend_limit',
        failure_message: 'The step reached its spend limit.',
        attempts: [anAttempt({ number: 1, limits }), anAttempt({ id: 2, number: 2, limits })],
        ...stepOverrides,
      }),
    ],
  })

const withStep = (run: Run, overrides: Partial<RunStep>): Run => ({
  ...run,
  steps: run.steps.map((s, i) => (i === 1 ? { ...s, ...overrides } : s)),
})

const withRetry = (run: Run, overrides: object): Run => ({
  ...run,
  retry: { ...run.retry, ...overrides } as Retry,
})

const cancelledRun = (by: string | null = 'user'): Run => ({
  ...withStep(failedRun(), { state: 'cancelled', failure_reason: '', failure_message: '' }),
  state: 'cancelled',
  cancelled_by: by,
})

const NO_LIMITS = { minutes: '', usd: '', turns: '', tokens: '' }

test('a Failed Run pins the reason, the Step to retry from and its limits', () => {
  const dock = failureDock(failedRun())
  assert.equal(dock?.stepKey, 'implement')
  assert.equal(dock?.reason, 'The step reached its spend limit.')
  assert.deepEqual(dock?.fields, { minutes: '30', usd: '5', turns: '', tokens: '' })
  assert.deepEqual(dock?.names, ['minutes', 'usd', 'turns'])
})

test('a Retry that goes back to an earlier Step names it, and says why', () => {
  const run = withRetry(failedRun(), { from_key: 'triage', note: 'The branch has moved.' })
  const dock = failureDock(run)
  assert.equal(dock?.stepKey, 'implement')
  assert.equal(dock?.fromKey, 'triage')
  assert.equal(dock?.note, 'The branch has moved.')
})

test('a Retry from where the Run ended names that Step and has no note', () => {
  const dock = failureDock(failedRun())
  assert.equal(dock?.fromKey, 'implement')
  assert.equal(dock?.note, null)
})

test('the reason is that of the latest record of the Step, not of one a Retry replaced', () => {
  const run = failedRun()
  const old = { ...run.steps[1], replaced: true, failure_message: 'The old failure.' }
  const dock = failureDock({ ...run, steps: [old, ...run.steps] })
  assert.equal(dock?.reason, 'The step reached its spend limit.')
})

test('a Failed Run whose Combine step conflicted pins the branches and files in its reason', () => {
  const message =
    'The Child Runs\' branches do not merge: nothing was changed. ' +
    'Merging cdeck/2-a onto cdeck/1-parent conflicts in: a.txt, b/c.txt.'
  const run = failedRun('combine', undefined, {
    failure_reason: 'combine_conflict',
    failure_message: message,
  })
  const dock = failureDock(run)
  assert.equal(dock?.stepKey, 'implement')
  assert.equal(dock?.reason, message)
})

test('a Run that did not fail has no dock, and a Step with no Attempt has no limits to raise', () => {
  assert.equal(failureDock({ ...failedRun(), state: 'running' }), null)
  const run = withRetry(withStep(failedRun('issue'), { attempts: [] }), {
    base_limits: {},
    limit_names: [],
  })
  assert.deepEqual(failureDock(run)?.fields, NO_LIMITS)
})

test('a Cancelled Run pins who cancelled it, the Step to retry from and its limits', () => {
  const dock = failureDock(cancelledRun())
  assert.equal(dock?.outcome, 'Cancelled')
  assert.equal(dock?.stepKey, 'implement')
  assert.equal(dock?.reason, 'Cancelled by you.')
  assert.deepEqual(dock?.fields, { minutes: '30', usd: '5', turns: '', tokens: '' })
  assert.equal(dock?.planLimitReset, null)
  assert.match(String(failureDock(cancelledRun('task_done'))?.reason), /Done/)
  assert.equal(failureDock(failedRun())?.outcome, 'Failed')
})

test('a Run cancelled at a Gate has no limits to raise', () => {
  const run = withRetry(withStep(cancelledRun(), { type: 'gate', attempts: [] }), {
    base_limits: {},
    limit_names: [],
  })
  assert.deepEqual(failureDock(run)?.fields, NO_LIMITS)
})

test('the dock is null whenever the backend does not offer a Retry, whatever the Steps', () => {
  const link = { run_id: 7, state: 'running' as const }
  const atJoin: Run = { ...cancelledRun(), steps: [aStep({ key: 'wait', type: 'join', state: 'cancelled' })] }
  const merge = withStep(cancelledRun(), { type: 'merge', output: { merge_commit: 'a'.repeat(40) } })
  const track = withStep(cancelledRun(), { type: 'gate', key: 'cdeck:track', attempts: [] })
  const runs = [
    failedRun(),
    cancelledRun(),
    { ...failedRun(), parent: link },
    atJoin,
    merge,
    track,
    { ...cancelledRun('blocker_dropped'), steps: [] },
  ]
  for (const run of runs) {
    assert.equal(failureDock({ ...run, retry: REFUSED }), null)
  }
})

test('the dock is formed from what the backend offers, and null for no Step that ended', () => {
  assert.equal(failureDock(failedRun())?.outcome, 'Failed')
  assert.equal(failureDock(cancelledRun())?.outcome, 'Cancelled')
  assert.equal(failureDock({ ...failedRun(), steps: [] }), null)
  // A Parent Cancelled At its Join whose Retry brings Child Runs back has a dock.
  const atJoin = withRetry(
    { ...cancelledRun(), steps: [aStep({ key: 'wait', type: 'join', state: 'cancelled' })] },
    { step_key: 'wait', base_limits: {}, limit_names: [], brings_children: true },
  )
  assert.equal(failureDock(atJoin)?.stepKey, 'wait')
})

test('a Combine step with resolve whose Agent never began offers the limits it takes', () => {
  const run = withRetry(withStep(failedRun('combine'), { attempts: [] }), {
    base_limits: {},
    limit_names: ['minutes', 'usd', 'turns'],
  })
  assert.deepEqual(failureDock(run)?.names, ['minutes', 'usd', 'turns'])
})

test('a Combine step offers the limits of its Agent to raise', () => {
  const run = failedRun('combine')
  assert.deepEqual(failureDock(run)?.names, ['minutes', 'usd', 'turns'])
  assert.deepEqual(failureDock(run)?.fields, { minutes: '30', usd: '5', turns: '', tokens: '' })
})

test('a Step that failed verifying pins the words of its reason', () => {
  for (const reason of ['verify_failed', 'verify_unavailable']) {
    const run = withStep(failedRun(), { failure_reason: reason, failure_message: null })
    assert.equal(failureDock(run)?.reason, reasonWords(reason))
  }
})

test('a Step whose Answer began no Attempt has no limit fields: Retry takes the file’s', () => {
  const run = withRetry(
    withStep(failedRun(), {
      attempts: [anAttempt({ limits: { minutes: 30, usd: 9 }, answer: 'Version 2.' })],
    }),
    { base_limits: {} },
  )
  assert.deepEqual(failureDock(run)?.fields, NO_LIMITS)
})

test('limits left as they were are not sent, and raised ones are', () => {
  const current = { minutes: 30, usd: 5, turns: null }
  assert.deepEqual(limitsToSend({ minutes: '30', usd: '5', turns: '', tokens: '' }, current), { limits: {} })
  assert.deepEqual(limitsToSend({ minutes: '60', usd: '7.5', turns: '40', tokens: '' }, current), {
    limits: { minutes: 60, usd: 7.5, turns: 40 },
  })
})

test('a Failed Codex step offers minutes and tokens to raise, and sends tokens as a whole number', () => {
  const limits = { minutes: 30, tokens: 2000000 }
  const run = withRetry(
    withStep(failedRun(), {
      failure_reason: 'token_limit',
      attempts: [anAttempt({ agent: 'codex', limits })],
    }),
    { base_limits: limits, limit_names: ['minutes', 'tokens'] },
  )
  const dock = failureDock(run)
  assert.deepEqual(dock?.names, ['minutes', 'tokens'])
  assert.deepEqual(dock?.fields, { minutes: '30', usd: '', turns: '', tokens: '2000000' })
  const edited = { ...dock!.fields, tokens: '5000000' }
  assert.deepEqual(limitsToSend(edited, limits), { limits: { tokens: 5000000 } })
  assert.match(String(limitsToSend({ ...edited, tokens: '1.5' }, limits).error), /tokens.*whole/)
})

test('a limit that is not a positive number, or turns that are not whole, are refused', () => {
  const current = { minutes: 30, usd: 5, turns: null }
  assert.match(String(limitsToSend({ minutes: '0', usd: '5', turns: '', tokens: '' }, current).error), /minutes/)
  assert.match(String(limitsToSend({ minutes: '30', usd: 'lots', turns: '', tokens: '' }, current).error), /usd/i)
  assert.match(String(limitsToSend({ minutes: '30', usd: '5', turns: '2.5', tokens: '' }, current).error), /turns/)
})

test('a Run stopped by a Plan limit pins when the limit resets, and is retried like any other', () => {
  const reset = '2027-01-15T08:00:00+00:00'
  const run = withStep(failedRun(), {
    failure_reason: 'stopped_by_plan_limit',
    failure_message: `It resets at ${reset}.`,
    attempts: [anAttempt({ limits: { minutes: 30 }, reset })],
  })
  const dock = failureDock(run)
  assert.match(String(dock?.reason), /^Stopped by Plan limit\. The limit resets /)
  assert.equal(dock?.planLimitReset, reset)
  assert.equal(dock?.stepKey, 'implement')
  assert.equal(failureDock(failedRun())?.planLimitReset, null)
})
