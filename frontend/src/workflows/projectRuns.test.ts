import assert from 'node:assert/strict'
import { test } from 'node:test'
import { groupRuns, queueRows, runRow } from './projectRuns.ts'

const run = (run_id: number, state: string, more: Record<string, unknown> = {}) => ({
  run_id,
  task_id: run_id * 10,
  task_title: `Task ${run_id}`,
  workflow_id: 'triage',
  workflow_name: 'Triage',
  state,
  step_key: 'look',
  created_at: '2027-01-01T10:00:00Z',
  finished_at: null,
  queued_for: null,
  queued_reset: null,
  queue_position: null,
  ...more,
})

const ids = (runs: { runId: number }[]) => runs.map((r) => r.runId)

test('nothing is grouped before the Runs are read, or with none', () => {
  assert.deepEqual(groupRuns(undefined), [])
  assert.deepEqual(groupRuns([]), [])
})

test('Runs are grouped At a Gate, Running, Queued, then finished, whatever order they come in', () => {
  const groups = groupRuns([
    run(1, 'completed'),
    run(2, 'queued'),
    run(3, 'running'),
    run(4, 'at_gate'),
    run(5, 'failed'),
    run(6, 'cancelled'),
  ])

  assert.deepEqual(
    groups.map((g) => [g.key, g.title, ids(g.rows)]),
    [
      ['at_gate', 'At a Gate', [4]],
      ['running', 'Running', [3]],
      ['queued', 'Queued', [2]],
      ['finished', 'Finished', [1, 5, 6]],
    ],
  )
})

test('a group with no Runs is left out', () => {
  assert.deepEqual(
    groupRuns([run(1, 'running')]).map((g) => g.key),
    ['running'],
  )
})

test("Queued Runs keep the server's Queue order, by position, not by id", () => {
  const groups = groupRuns([
    run(1, 'queued', { queue_position: 2 }),
    run(2, 'queued', { queue_position: 1 }),
  ])

  assert.deepEqual(ids(groups[0].rows), [2, 1])
})

test('finished Runs keep the order given, the newest first', () => {
  const groups = groupRuns([run(9, 'failed'), run(8, 'completed'), run(7, 'cancelled')])

  assert.deepEqual(ids(groups[0].rows), [9, 8, 7])
})

test('a row gives the Task, the Workflow, the Step and the state in the words of the glossary', () => {
  const row = runRow(run(4, 'at_gate', { step_key: 'ask' }), Date.parse('2027-01-01T10:12:00Z'))

  assert.equal(row.taskTitle, 'Task 4')
  assert.equal(row.workflowName, 'Triage')
  assert.equal(row.stepKey, 'ask')
  assert.equal(row.stateLabel, 'At a Gate')
})

test('an unfinished Run has taken the time since it began', () => {
  const row = runRow(run(1, 'running'), Date.parse('2027-01-01T10:12:00Z'))

  assert.equal(row.elapsed, '12 min')
})

test('a finished Run has taken the time from its start to its end, however late it is now', () => {
  const row = runRow(
    run(1, 'completed', { finished_at: '2027-01-01T10:03:00Z' }),
    Date.parse('2027-01-05T00:00:00Z'),
  )

  assert.equal(row.elapsed, '3 min')
})

test('a Queued Run says its place in the Queue and when the Plan limit resets', () => {
  const row = runRow(
    run(1, 'queued', {
      queued_for: 'plan_limit',
      queued_reset: '2027-01-01T15:00:00Z',
      queue_position: 2,
    }),
    Date.parse('2027-01-01T10:12:00Z'),
    (utc) => `at ${utc}`,
  )

  assert.equal(row.queuePosition, 2)
  assert.match(row.waiting ?? '', /Plan limit/)
  assert.match(row.waiting ?? '', /at 2027-01-01T15:00:00Z/)
})

test('a Run that is not Queued waits for nothing', () => {
  assert.equal(runRow(run(1, 'running'), 0).waiting, null)
})

test('the Queue is only the Queued Runs, in the order they will run, not the order they come in', () => {
  const rows = queueRows([
    run(1, 'running'),
    run(2, 'queued', { queue_position: 2 }),
    run(3, 'completed'),
    run(4, 'queued', { queue_position: 1 }),
    run(5, 'at_gate'),
  ])

  assert.deepEqual(ids(rows), [4, 2])
  assert.deepEqual(
    rows.map((r) => r.position),
    [1, 2],
  )
})

test('there is no Queue before the Runs are read, or with no Queued Run', () => {
  assert.deepEqual(queueRows(undefined), [])
  assert.deepEqual(queueRows([run(1, 'running')]), [])
})

test('a Run held by the Plan limits shows when they reset; one held otherwise shows no time', () => {
  const rows = queueRows(
    [
      run(1, 'queued', {
        queue_position: 1,
        queued_for: 'plan_limit',
        queued_reset: '2027-01-01T15:00:00Z',
      }),
      run(2, 'queued', { queue_position: 2, queued_for: 'cap' }),
      run(3, 'queued', { queue_position: 3, queued_for: 'plan_limit', queued_reset: null }),
    ],
    0,
    (utc) => `at ${utc}`,
  )

  assert.equal(rows[0].resetAt, 'at 2027-01-01T15:00:00Z')
  assert.equal(rows[1].resetAt, null)
  assert.equal(rows[2].resetAt, null)
})

test('a Queued Run says why it waits, short', () => {
  const rows = queueRows([
    run(1, 'queued', { queue_position: 1, queued_for: 'plan_limit' }),
    run(2, 'queued', { queue_position: 2, queued_for: 'cap' }),
    run(3, 'queued', { queue_position: 3, queued_for: 'session' }),
    run(4, 'queued', { queue_position: 4, queued_for: 'worktree' }),
    run(5, 'queued', { queue_position: 5, queued_for: null }),
  ])

  assert.deepEqual(
    rows.map((r) => r.heldBy),
    ['Plan limits', 'Agent step limit', 'Session open', 'Worktree being made', null],
  )
})
