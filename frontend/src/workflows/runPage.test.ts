import assert from 'node:assert/strict'
import { test } from 'node:test'
import type { Run, RunAttempt } from './api.ts'
import { runPage } from './runPage.ts'
import { aRun, anAttempt, aStep } from './fixtures/run.ts'

const page = (run: Run) => runPage(run, { models: undefined })

const NO_NOTES = {
  review: null,
  cancelled: null,
  queued: null,
  model: null,
  totalCost: null,
}

/** A Run with one Step whose Attempts are as given. */
const withAttempts = (...attempts: Partial<RunAttempt>[]): Run =>
  aRun({ steps: [aStep({ attempts: attempts.map((a, i) => anAttempt({ id: i + 1, ...a })) })] })

const totalOf = (...attempts: Partial<RunAttempt>[]) => page(withAttempts(...attempts)).notes.totalCost

const failedRun = (overrides: Partial<Run> = {}): Run =>
  aRun({
    state: 'failed',
    retry: {
      offered: true,
      step_key: 'implement',
      base_limits: { minutes: 30 },
      limit_names: ['minutes'],
      brings_children: false,
    },
    steps: [
      aStep({
        state: 'failed',
        failure_reason: 'spend_limit',
        failure_message: 'The step reached its spend limit.',
        attempts: [anAttempt({ state: 'failed', cost_usd: 1 })],
      }),
    ],
    ...overrides,
  })

test('a Failed Run offered a Retry shows its header, the cost and the failure dock', () => {
  const run = failedRun({
    task_title: 'Fix it',
    workflow_name: 'Pipeline',
    gate_count: 2,
    reached_file_changing_step: true,
    model: 'opus',
    model_agent: 'claude',
  })
  assert.deepEqual(page(run), {
    header: {
      taskTitle: 'Fix it',
      workflow: 'Pipeline · 2 Gates',
      state: 'failed',
      stateLabel: 'Failed',
      track: { track: 'untriaged', rule: null, assessment: null, why: null },
      cancellable: false,
      cancelQuestion:
        'Cancel the Run of Pipeline on “Fix it”? Its Agent step is stopped, and what it had done stays as it is.',
    },
    notes: {
      review: "Review this Run's code like a stranger's pull request: an Agent wrote it.",
      cancelled: null,
      queued: null,
      model: 'Model: opus',
      totalCost: 'Total cost $1.00 (estimate)',
    },
    dock: {
      kind: 'failure',
      outcome: 'Failed',
      stepKey: 'implement',
      fromKey: 'implement',
      note: null,
      reason: 'The step reached its spend limit.',
      planLimitReset: null,
      names: ['minutes'],
      fields: { minutes: '30', usd: '', turns: '', tokens: '' },
    },
    waits: { label: 'Failed', key: 'failure:1:1:' },
  })
})

test('a Cancelled Run with its Parent says so and points to the Parent, with no dock', () => {
  const run = aRun({
    state: 'cancelled',
    cancelled_by: 'parent_cancelled',
    parent: {
      run_id: 7,
      task_id: 2, task_number: 2,
      task_title: 'Big',
      workflow_name: 'Plan',
      state: 'cancelled',
      base: null,
      created_at: '2026-01-01T00:00:00Z',
      finished_at: null,
    },
  })
  assert.deepEqual(page(run), {
    header: {
      taskTitle: 'A Task',
      workflow: 'Pipeline · no Gates',
      state: 'cancelled',
      stateLabel: 'Cancelled',
      track: { track: 'untriaged', rule: null, assessment: null, why: null },
      cancellable: false,
      cancelQuestion:
        'Cancel the Run of Pipeline on “A Task”? Its Agent step is stopped, and what it had done stays as it is.',
    },
    notes: {
      ...NO_NOTES,
      cancelled: {
        text: 'Cancelled because its Parent Run was Cancelled. Retry the Parent Run to carry it on.',
        parentRunId: 7,
      },
    },
    dock: null,
    waits: null,
  })
})

test('the cancelled note is left to the failure dock where the dock carries the reason', () => {
  const run = failedRun({ state: 'cancelled', cancelled_by: 'user' })
  run.steps[0].state = 'cancelled'
  const { notes, dock } = page(run)
  assert.equal(notes.cancelled, null)
  assert.equal(dock?.kind, 'failure')
  assert.equal(dock?.kind === 'failure' && dock.reason, 'Cancelled by you.')
})

test('a Run At a Gate pins its Gate and can be cancelled', () => {
  const run = aRun({
    state: 'at_gate',
    gate: {
      step_key: 'ask',
      message: 'Post it?',
      answers: ['go', 'no'],
      effects: [],
      track: null,
      workflow_name: 'Pipeline',
      workflow_gate_count: 1,
      delegations: [],
    },
  })
  assert.deepEqual(page(run), {
    header: {
      taskTitle: 'A Task',
      workflow: 'Pipeline · no Gates',
      state: 'at_gate',
      stateLabel: 'At a Gate',
      track: { track: 'untriaged', rule: null, assessment: null, why: null },
      cancellable: true,
      cancelQuestion:
        'Cancel the Run of Pipeline on “A Task”? Its Agent step is stopped, and what it had done stays as it is.',
    },
    notes: NO_NOTES,
    dock: {
      kind: 'gate',
      stepKey: 'ask',
      message: 'Post it?',
      answers: ['go', 'no'],
      effects: [],
      about: { track: null, workflow: 'Pipeline', gateCount: 1 },
      delegations: [],
      trackChange: null,
      resolutions: null,
      findings: null,
      suggestion: null,
    },
    waits: { label: 'Gate', key: 'gate:ask' },
  })
})

test('an Asking Run pins its questions', () => {
  const run = aRun({
    state: 'asking',
    asking: { step_key: 'triage', attempt_id: 4, questions: 'What version?', carry_on_fails: true },
  })
  assert.deepEqual(page(run), {
    header: {
      taskTitle: 'A Task',
      workflow: 'Pipeline · no Gates',
      state: 'asking',
      stateLabel: 'Asking',
      track: { track: 'untriaged', rule: null, assessment: null, why: null },
      cancellable: true,
      cancelQuestion:
        'Cancel the Run of Pipeline on “A Task”? Its Agent step is stopped, and what it had done stays as it is.',
    },
    notes: NO_NOTES,
    dock: {
      kind: 'asking',
      stepKey: 'triage',
      attemptId: 4,
      questions: 'What version?',
      carryOnFails: true,
    },
    waits: { label: 'Questions', key: 'asking:4' },
  })
})

test('a running Run with nothing to say has no notes and no dock', () => {
  const { notes, dock } = page(aRun())
  assert.deepEqual(notes, NO_NOTES)
  assert.equal(dock, null)
})

test('a Queued Run says why it waits', () => {
  const { notes } = page(aRun({ state: 'queued', queued_for: 'cap' }))
  assert.deepEqual(notes, {
    ...NO_NOTES,
    queued: 'Queued: another Agent step is running, and only so many run at once.',
  })
})

test('a local Attempt adds nothing to the cost of a Run and is not one whose cost is unknown', () => {
  const local = { cost_usd: null, state: 'succeeded', backend: 'ollama' }
  assert.equal(totalOf(local), 'Total cost none (local)')
  assert.equal(totalOf(local, { cost_usd: 0.5, state: 'succeeded' }), 'Total cost $0.50 (estimate)')
})

test('the cost of a Run with Codex Attempts says Codex cost is not reported, never $0', () => {
  const codex = { cost_usd: null, state: 'succeeded', token_limit: 2_000_000 }
  assert.equal(totalOf(codex), 'Total cost not reported')
  assert.equal(
    totalOf(codex, { cost_usd: 0.5, state: 'succeeded' }),
    'Total cost $0.50 (estimate) · Codex cost not reported',
  )
})

test('a Run totals the cost of every Attempt of every Step, as an estimate', () => {
  const run = aRun({
    steps: [
      aStep({
        id: 1,
        attempts: [anAttempt({ cost_usd: 1, state: 'failed' }), anAttempt({ id: 2, cost_usd: 0.2, state: 'succeeded' })],
      }),
      aStep({ id: 2, key: 'verify', attempts: [] }),
      aStep({ id: 3, key: 'review', attempts: [anAttempt({ id: 3, cost_usd: 0.03, state: 'succeeded' })] }),
    ],
  })
  assert.equal(page(run).notes.totalCost, 'Total cost $1.23 (estimate)')
})

test('costs are added unrounded and only the total is rounded', () => {
  assert.equal(
    totalOf({ cost_usd: 0.004, state: 'succeeded' }, { cost_usd: 0.004, state: 'succeeded' }),
    'Total cost $0.01 (estimate)',
  )
})

test('a total over Attempts of unknown cost is a minimum that says how many it leaves out', () => {
  const known = { cost_usd: 1.23, state: 'succeeded' } as const
  assert.equal(
    totalOf(known, { cost_usd: null, state: 'failed' }),
    "At least $1.23 (estimate) · 1 Attempt's cost unknown",
  )
  assert.equal(
    totalOf(known, { cost_usd: null, state: 'failed' }, { cost_usd: null, state: 'cancelled' }),
    "At least $1.23 (estimate) · 2 Attempts' costs unknown",
  )
})

test('a running Attempt is said to be running, not counted among the unknown costs', () => {
  const known = { cost_usd: 1.23, state: 'succeeded' } as const
  assert.equal(
    totalOf(known, { cost_usd: null, state: 'running' }),
    'At least $1.23 (estimate) · 1 Attempt still running',
  )
  assert.equal(
    totalOf(known, { cost_usd: null, state: 'failed' }, { cost_usd: null, state: 'running' }),
    "At least $1.23 (estimate) · 1 Attempt's cost unknown · 1 Attempt still running",
  )
})

test('a total with no known cost is unknown, whether the Attempts ended or not', () => {
  assert.equal(totalOf({ cost_usd: null, state: 'failed' }), 'Total cost unknown')
  assert.equal(totalOf({ cost_usd: null, state: 'running' }), 'Total cost unknown')
})

test('a reported cost of zero is a known cost', () => {
  assert.equal(totalOf({ cost_usd: 0, state: 'succeeded' }), 'Total cost $0.00 (estimate)')
})

test('a Run with no Attempts has no total', () => {
  assert.equal(page(aRun({ steps: [aStep({ attempts: [] })] })).notes.totalCost, null)
  assert.equal(page(aRun()).notes.totalCost, null)
})

test('cancelling a Parent Run says its unfinished Child Runs are cancelled too', () => {
  const child = (state: Run['children'][number]['state']): Run['children'][number] => ({
    run_id: 2,
    task_id: 2, task_number: 2,
    task_title: 'Part',
    workflow_name: 'Plan',
    state,
    base: null,
    created_at: '2026-01-01T00:00:00Z',
    finished_at: null,
  })
  const asked = page(aRun({ children: [child('running'), child('completed'), child('queued')] }))
    .header.cancelQuestion
  assert.match(asked, /2 unfinished Child Runs are cancelled too/)
  assert.doesNotMatch(page(aRun()).header.cancelQuestion, /Child/)
})

test('a Failed Child Run whose Parent has ended points to the Parent, and one whose Parent goes on does not', () => {
  const parent = (state: Run['state']): NonNullable<Run['parent']> => ({
    run_id: 7,
    task_id: 2, task_number: 2,
    task_title: 'Big',
    workflow_name: 'Plan',
    state,
    base: null,
    created_at: '2026-01-01T00:00:00Z',
    finished_at: null,
  })
  for (const state of ['cancelled', 'failed', 'completed'] as const) {
    const { notes } = page(aRun({ state: 'failed', parent: parent(state) }))
    assert.equal(notes.cancelled?.parentRunId, 7)
  }
  assert.equal(page(aRun({ state: 'failed', parent: parent('running') })).notes.cancelled, null)
})

const askingRun = (attemptId: number): Run =>
  aRun({
    state: 'asking',
    asking: { step_key: 'implement', attempt_id: attemptId, questions: 'Which one?', carry_on_fails: false },
  })

const gateRun = (stepId: number): Run =>
  aRun({
    state: 'at_gate',
    gate: { step_key: 'ok', message: 'Build it?', answers: ['go'] } as unknown as Run['gate'],
    steps: [
      aStep({ id: 1, key: 'ok', type: 'gate', state: 'succeeded' }),
      aStep({ id: stepId, key: 'ok', type: 'gate', state: 'waiting' }),
    ],
  })

test('what waits is named by what it is, and nothing waits without a dock', () => {
  assert.equal(page(askingRun(3)).waits?.label, 'Questions')
  assert.equal(page(gateRun(2)).waits?.label, 'Gate')
  assert.equal(page(failedRun()).waits?.label, 'Failed')
  const cancelled = failedRun({ state: 'cancelled', steps: [aStep({ state: 'cancelled' })] })
  assert.equal(page(cancelled).waits?.label, 'Cancelled')
  assert.equal(page(aRun({ state: 'running' })).waits, null)
})

test('what waits keeps its key when the Run is read again, and the next thing has another', () => {
  const key = (run: Run) => page(run).waits?.key
  assert.equal(key(askingRun(3)), key(askingRun(3)))
  assert.notEqual(key(askingRun(3)), key(askingRun(4)))
  // The same Gate in the next Pass of a Repeat is another Step.
  assert.equal(key(gateRun(2)), key(gateRun(2)))
  assert.notEqual(key(gateRun(2)), key(gateRun(5)))
  // The same Step failing again after a Retry has one Attempt more.
  const again = failedRun({
    steps: [aStep({ state: 'failed', attempts: [anAttempt(), anAttempt({ id: 2, number: 2 })] })],
  })
  assert.equal(key(failedRun()), key(failedRun()))
  assert.notEqual(key(failedRun()), key(again))
})
