import assert from 'node:assert/strict'
import { test } from 'node:test'
import { groupRuns, queueRows, runRow } from './projectRuns.ts'
import type { RunState } from './runStates.ts'

const run = (run_id: number, state: RunState, more: Record<string, unknown> = {}) => ({
  run_id,
  task_id: run_id * 10,
  task_title: `Task ${run_id}`,
  workflow_id: 'triage',
  workflow_name: 'Triage',
  state,
  step_key: 'look',
  priority: 'normal' as const,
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

test('Runs At a Join are a group of their own, between those asking and those Running', () => {
  const groups = groupRuns([run(1, 'running'), run(2, 'at_join'), run(3, 'asking')])

  assert.deepEqual(
    groups.map((g) => [g.title, ids(g.rows), g.rows.map((r) => r.stateLabel)]),
    [
      ['Has questions', [3], ['Has questions']],
      ['At a Join', [2], ['At a Join']],
      ['Running', [1], ['Running']],
    ],
  )
})

test('Asking Runs are a group of their own, apart from those At a Gate', () => {
  const groups = groupRuns([run(1, 'running'), run(2, 'asking'), run(3, 'at_gate')])

  assert.deepEqual(
    groups.map((g) => [g.title, ids(g.rows), g.rows.map((r) => r.stateLabel)]),
    [
      ['At a Gate', [3], ['At a Gate']],
      ['Has questions', [2], ['Has questions']],
      ['Running', [1], ['Running']],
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

test('a Queued Run that is not Normal says its Priority as a word', () => {
  const rows = queueRows([
    run(1, 'queued', { queue_position: 1, priority: 'urgent' }),
    run(2, 'queued', { queue_position: 2 }),
    run(3, 'queued', { queue_position: 3, priority: 'low' }),
  ])

  assert.deepEqual(
    rows.map((r) => r.priority),
    ['Urgent priority', null, 'Low priority'],
  )
})

test('there is no Queue before the Runs are read, or with no Queued Run', () => {
  assert.deepEqual(queueRows(undefined), [])
  assert.deepEqual(queueRows([run(1, 'running')]), [])
})

test('a Queued Run says why it waits as the Run page does, with when a Plan limit resets', () => {
  const rows = queueRows(
    [
      run(1, 'queued', {
        queue_position: 1,
        queued_for: 'plan_limit',
        queued_reset: '2027-01-01T15:00:00Z',
      }),
      run(2, 'queued', { queue_position: 2, queued_for: 'cap' }),
      run(3, 'queued', { queue_position: 3, queued_for: null }),
    ],
    0,
    (utc) => `at ${utc}`,
  )

  assert.match(rows[0].reason ?? '', /Plan limit/)
  assert.match(rows[0].reason ?? '', /at 2027-01-01T15:00:00Z/)
  assert.match(rows[1].reason ?? '', /another Agent step/)
  assert.equal(rows[2].reason, null)
})
