import assert from 'node:assert/strict'
import { test } from 'node:test'
import type { RunState } from './runStates.ts'
import { childLine, gateCountText, runTimeline, workflowHeader } from './runTimeline.ts'

const step = (key: string, type: string, state: string) => ({ key, type, state })
const child = (over: { run_id?: number; state?: RunState; base?: string | null; finished_at?: string | null } = {}) => ({
  run_id: 7,
  task_title: 'Add login',
  state: 'running' as const,
  base: null as string | null,
  created_at: '2026-01-01T10:00:00',
  finished_at: null as string | null,
  ...over,
})
const outlined = (key: string, type: string) => ({ key, type, detail: null, branches: [] })
const outline = [
  outlined('plan', 'agent'),
  outlined('ask', 'gate'),
  outlined('split', 'delegate'),
  outlined('ship', 'agent'),
]
const NOW = Date.parse('2026-01-01T10:02:05Z')

test('the Steps the Run reached are rows in order, and a Skipped one is not a row', () => {
  const { rows } = runTimeline(
    {
      steps: [step('a', 'agent', 'succeeded'), step('b', 'agent', 'skipped'), step('c', 'gate', 'waiting')],
      outline: [],
      children: [],
    },
    false,
    NOW,
  )

  assert.deepEqual(
    rows.map((r) => r.key),
    ['a', 'c'],
  )
})

test('only a running Step is expanded', () => {
  const { rows } = runTimeline(
    {
      steps: [step('a', 'agent', 'succeeded'), step('b', 'agent', 'running'), step('c', 'agent', 'failed')],
      outline: [],
      children: [],
    },
    false,
    NOW,
  )

  assert.deepEqual(
    rows.map((r) => r.expanded),
    [false, true, false],
  )
})

test('Child Runs nest under their Delegate step and under no other', () => {
  const { rows } = runTimeline(
    {
      steps: [step('plan', 'agent', 'succeeded'), step('split', 'delegate', 'succeeded')],
      outline,
      children: [child({ run_id: 1 }), child({ run_id: 2, state: 'queued' })],
    },
    false,
    NOW,
  )

  assert.deepEqual(rows[0].children, [])
  assert.deepEqual(
    rows[1].children.map((c) => c.runId),
    [1, 2],
  )
})

test('Child Runs show under no row where the Run has not reached its Delegate step', () => {
  const { rows } = runTimeline(
    { steps: [step('plan', 'agent', 'running')], outline, children: [child()] },
    false,
    NOW,
  )

  assert.deepEqual(rows[0].children, [])
})

test('Steps not reached are hidden unless asked for, and then come after the rows', () => {
  const run = { steps: [step('plan', 'agent', 'running')], outline, children: [] }

  assert.deepEqual(runTimeline(run, false, NOW).unreached, [])
  assert.deepEqual(
    runTimeline(run, true, NOW).unreached.map((r) => r.key),
    ['ask', 'split', 'ship'],
  )
  assert.equal(runTimeline(run, false, NOW).hasUnreached, true)
})

test('a Child Run reads its state, base and time', () => {
  assert.deepEqual(childLine(child({ base: 'abcdef1234567' }), NOW), {
    runId: 7,
    title: 'Add login',
    state: 'Running',
    base: 'builds on abcdef1',
    time: '2 min 5 s',
  })
})

test('a Child Run with no base says where it starts, or that it has not yet', () => {
  assert.equal(childLine(child({ state: 'completed' }), NOW).base, 'starts from the default branch')
  assert.equal(childLine(child({ state: 'queued' }), NOW).base, 'base set when it starts')
})

test('a finished Child Run reads the time it took, and a queued one has none', () => {
  const done = child({ state: 'completed', finished_at: '2026-01-01T10:01:00' })
  assert.equal(childLine(done, NOW).time, '1 min')
  assert.equal(childLine(child({ state: 'queued' }), NOW).time, 'not started')
})

test('the Gate count reads in words', () => {
  assert.equal(gateCountText(0), 'no Gates')
  assert.equal(gateCountText(1), '1 Gate')
  assert.equal(gateCountText(3), '3 Gates')
})

test('the header names the Workflow it picked and its Gate count', () => {
  assert.equal(workflowHeader({ workflow_name: 'Small change', gate_count: 2 }), 'Small change · 2 Gates')
})

const withAttempt = (state: string, over: Record<string, unknown> = {}) => ({
  ...step('work', 'agent', 'running'),
  attempts: [
    {
      state,
      activity_line: 'running tests on the marker helper',
      activity_at: '2026-01-01T10:01:00',
      ...over,
    },
  ],
})

const activityOf = (s: ReturnType<typeof withAttempt> | ReturnType<typeof step>) =>
  runTimeline({ steps: [s], outline: [], children: [] }, false, NOW).rows[0].activity

test('the running Agent step shows its Activity line, with its age for the hover', () => {
  assert.deepEqual(activityOf(withAttempt('running')), {
    line: 'running tests on the marker helper',
    age: 'Updated 1 min 5 s ago',
  })
})

test('there is no Activity line before the first, with the setting Off, or once the Attempt ended', () => {
  assert.equal(activityOf(withAttempt('running', { activity_line: null, activity_at: null })), null)
  assert.equal(activityOf(withAttempt('running', { activity_line: undefined })), null)
  assert.equal(activityOf(withAttempt('succeeded')), null)
  assert.equal(activityOf(step('work', 'agent', 'running')), null)
})

test('no other Step gets an Activity line, nor a Step that is not running', () => {
  assert.equal(activityOf({ ...withAttempt('running'), type: 'model' }), null)
  assert.ok(activityOf({ ...withAttempt('running'), type: 'combine' }))
  assert.equal(activityOf({ ...withAttempt('running'), state: 'succeeded' }), null)
})

const looped = [
  outlined('polish', 'repeat'),
  outlined('wrap_up', 'agent'),
].map((o) =>
  o.key === 'polish'
    ? { ...o, branches: [{ name: 'steps', steps: [outlined('review', 'agent'), outlined('fix', 'agent')] }] }
    : o,
)
const inPass = (key: string, state: string, pass: number) => ({
  ...step(key, 'agent', state),
  pass_number: pass,
})

test('a Repeat is one row with its Passes under it, and its body Steps are not rows of the Run', () => {
  const { rows, unreached } = runTimeline(
    {
      steps: [
        { ...step('polish', 'repeat', 'running'), max_passes: 2 },
        inPass('review', 'succeeded', 1),
        inPass('fix', 'succeeded', 1),
        inPass('review', 'running', 2),
      ],
      outline: looped,
      children: [],
    },
    true,
    NOW,
  )

  assert.deepEqual(
    rows.map((r) => r.key),
    ['polish'],
  )
  assert.deepEqual(
    rows[0].passes.map((p) => [p.heading, p.open, p.entries.length]),
    [
      ['Pass 1 of 2', false, 2],
      ['Pass 2 of 2', true, 2],
    ],
  )
  // Of the second Pass, the review runs and the fix is yet to come.
  assert.deepEqual(rows[0].passes[1].entries.map((e) => e.kind), ['step', 'to-come'])
  assert.equal(rows[0].passes[1].entries[0].kind === 'step' && rows[0].passes[1].entries[0].row.expanded, true)
  // What the Run has not reached is not what its Passes hold.
  assert.deepEqual(unreached.map((r) => r.key), ['wrap_up'])
})

test('a failed Step the Run went on past stays a failed row beside the later ones', () => {
  const { rows } = runTimeline(
    {
      steps: [step('describe', 'agent', 'failed'), step('merge', 'merge', 'succeeded')],
      outline: [],
      children: [],
    },
    false,
    NOW,
  )

  assert.deepEqual(
    rows.map((r) => [r.key, r.state]),
    [
      ['describe', 'failed'],
      ['merge', 'succeeded'],
    ],
  )
})

test('a Step that a Retry replaced stays a row, and does not count as reached', () => {
  const run = {
    steps: [{ ...step('plan', 'agent', 'succeeded'), replaced: true }],
    outline,
    children: [],
  }
  const { rows, unreached } = runTimeline({ ...run, outline: [outlined('plan', 'agent')] }, true, NOW)
  assert.deepEqual(rows.map((row) => row.key), ['plan'])
  assert.deepEqual(unreached.map((row) => row.key), ['plan'])
})
