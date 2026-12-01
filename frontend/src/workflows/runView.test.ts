import assert from 'node:assert/strict'
import { test } from 'node:test'
import {
  attemptFigures,
  cardRunLine,
  describeEvent,
  cancelQuestion,
  cancelledNote,
  formatDuration,
  isUnfinished,
  outlineRows,
  reachedSteps,
  stepsNotReached,
  runStateLabel,
  type OutlineSource,
} from './runView.ts'

const summary = (state: string, step_key: string | null = 'triage') => ({
  task_id: 1,
  run_id: 7,
  workflow_name: 'Triage',
  state,
  step_key,
  finished_at: null,
})

test('a Queued or Running Run puts the name of its Step on the Card', () => {
  for (const state of ['queued', 'running']) {
    assert.deepEqual(cardRunLine(summary(state)), {
      runId: 7,
      tone: 'active',
      text: 'triage',
    })
  }
})

test('a Run that has not reached a Step says only that it is Queued', () => {
  assert.equal(cardRunLine(summary('queued', null))?.text, 'Queued')
})

test('a Run that ended is a quiet Last Run line', () => {
  assert.deepEqual(cardRunLine(summary('completed')), {
    runId: 7,
    tone: 'quiet',
    text: 'Last Run: Completed',
  })
  assert.equal(cardRunLine(summary('cancelled'))?.text, 'Last Run: Cancelled')
})

test('a Failed Run is a red banner and one At a Gate an amber one', () => {
  assert.equal(cardRunLine(summary('failed'))?.tone, 'failed')
  assert.equal(cardRunLine(summary('at_gate'))?.tone, 'gate')
})

test('a Task that has had no Run has no line', () => {
  assert.equal(cardRunLine(undefined), null)
})

test('Run states are named as the glossary does', () => {
  assert.equal(runStateLabel('at_gate'), 'At a Gate')
  assert.equal(runStateLabel('running'), 'Running')
})

test('durations read in seconds, minutes and hours', () => {
  assert.equal(formatDuration(1200), '1.2 s')
  assert.equal(formatDuration(125_000), '2 min 5 s')
  assert.equal(formatDuration(3_700_000), '1 h 1 min')
  assert.equal(formatDuration(null), 'unknown')
})

const attempt = {
  cost_usd: 0.0123,
  turns: 3,
  duration_ms: 90_000,
  limits: { minutes: 30, usd: 5, turns: null },
}

test('an Attempt shows its time and spend against its limits, the spend as an estimate', () => {
  assert.deepEqual(attemptFigures(attempt), {
    time: '1 min 30 s of 30 min',
    spend: '$0.01 of $5.00 (estimate)',
    turns: '3 turns',
  })
})

test('an Attempt that never reported its cost does not say it cost nothing', () => {
  const figures = attemptFigures({ ...attempt, cost_usd: null, duration_ms: null })
  assert.equal(figures.spend, 'unknown of $5.00')
  assert.equal(figures.time, 'unknown of 30 min')
})

test('a turn limit, where there is one, is shown', () => {
  const figures = attemptFigures({ ...attempt, limits: { ...attempt.limits, turns: 10 } })
  assert.equal(figures.turns, '3 of 10 turns')
})

test('log events read as one line each, saying what kind they are', () => {
  assert.deepEqual(describeEvent({ kind: 'text', text: 'Looking.' }), {
    kind: 'text',
    text: 'Looking.',
  })
  assert.deepEqual(describeEvent({ kind: 'tool_use', summary: 'Bash ls' }), {
    kind: 'tool_use',
    text: 'Bash ls',
  })
  assert.deepEqual(describeEvent({ kind: 'tool_result', status: 'error' }), {
    kind: 'tool_result',
    text: 'The tool failed.',
  })
  assert.deepEqual(describeEvent({ kind: 'permission_denial', summary: 'Bash gh issue' }), {
    kind: 'permission_denial',
    text: 'Denied: Bash gh issue',
  })
  assert.equal(describeEvent({ kind: 'note', text: 'Claude Code started.' })?.text, 'Claude Code started.')
})

test('a usage reading and an event of a kind not known are left out of the log', () => {
  assert.equal(describeEvent({ kind: 'usage', cost_usd: 1 }), null)
  assert.equal(describeEvent({ kind: 'from_the_future' }), null)
})

const PIPELINE: OutlineSource[] = [
  { key: 'triage', type: 'agent', detail: null, branches: [] },
  {
    key: 'route',
    type: 'condition',
    detail: 'triage.outcome',
    branches: [
      { name: 'go', steps: [{ key: 'ask', type: 'gate', detail: null, branches: [] }] },
      { name: 'otherwise', steps: [{ key: 'label', type: 'issue', detail: null, branches: [] }] },
    ],
  },
  { key: 'after', type: 'agent', detail: null, branches: [] },
]

test('only a Run that has not ended can be Cancelled', () => {
  for (const state of ['queued', 'running', 'at_gate']) assert.equal(isUnfinished(state), true)
  for (const state of ['completed', 'failed', 'cancelled']) assert.equal(isUnfinished(state), false)
})

test('the question before a Cancel names the Workflow and the Task', () => {
  const question = cancelQuestion({ workflow_name: 'Triage', task_title: 'Fix it' })
  assert.match(question, /Triage/)
  assert.match(question, /Fix it/)
})

test('a Cancelled Run says whether the user did it, and a Run not Cancelled says nothing', () => {
  assert.equal(cancelledNote({ state: 'cancelled', cancelled_by: 'user' }), 'Cancelled by you.')
  assert.match(cancelledNote({ state: 'cancelled', cancelled_by: 'task_done' }) ?? '', /Done/)
  assert.equal(cancelledNote({ state: 'cancelled', cancelled_by: null }), 'Cancelled.')
  assert.equal(cancelledNote({ state: 'failed', cancelled_by: null }), null)
})

test('a Step a Condition passed by is not a Step the Run reached', () => {
  const steps = [
    { key: 'triage', state: 'succeeded' },
    { key: 'route', state: 'succeeded' },
    { key: 'label', state: 'skipped' },
    { key: 'ask', state: 'running' },
  ]
  assert.deepEqual(
    reachedSteps(steps).map((s) => s.key),
    ['triage', 'route', 'ask'],
  )
})

test('the Steps not reached are those skipped and those the Run never came to, in file order', () => {
  const steps = [
    { key: 'triage', state: 'succeeded' },
    { key: 'route', state: 'succeeded' },
    { key: 'label', state: 'skipped' },
    { key: 'ask', state: 'cancelled' },
  ]
  assert.deepEqual(
    stepsNotReached(steps, PIPELINE).map((r) => r.key),
    ['label', 'after'],
  )
  assert.deepEqual(stepsNotReached([], []), [])
})

test('the outline lists Steps in order, a Condition followed by its branches one level deeper', () => {
  const steps: OutlineSource[] = [
    { key: 'triage', type: 'agent', detail: 'skill', branches: [] },
    {
      key: 'route',
      type: 'condition',
      detail: 'triage.outcome',
      branches: [
        {
          name: 'go',
          steps: [{ key: 'ask', type: 'gate', detail: 'Go?', branches: [] }],
        },
        { name: 'otherwise', steps: [] },
      ],
    },
  ]
  assert.deepEqual(
    outlineRows(steps).map((r) => [r.depth, r.branch ?? r.key]),
    [
      [0, 'triage'],
      [0, 'route'],
      [1, 'go'],
      [2, 'ask'],
      [1, 'otherwise'],
    ],
  )
})
