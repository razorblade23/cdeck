import assert from 'node:assert/strict'
import { test } from 'node:test'
import { deskNavCount, deskRows, filterByProject, type NeedsYouItem, type NeedsYouRun } from './deskView.ts'

const run = (run_id: number, over: Partial<NeedsYouRun> = {}): NeedsYouItem => ({
  kind: 'run',
  project_id: 1,
  project_name: 'Mine',
  task_id: run_id * 10,
  task_title: `Task ${run_id}`,
  run_id,
  state: 'at_gate',
  track: 'small',
  step_key: 'plan',
  has_questions: false,
  parent_run_id: null,
  parent_task_title: null,
  ...over,
})
const session = (task_id: number, project_id = 1): NeedsYouItem => ({
  kind: 'session',
  project_id,
  project_name: 'Mine',
  task_id,
  task_title: `Task ${task_id}`,
  session_state: 'needs_input',
})

test('the nav item has no count at zero or before the Desk is read', () => {
  assert.equal(deskNavCount([]), null)
  assert.equal(deskNavCount(undefined), null)
})

test('the nav item counts every item, and says so for a screen reader', () => {
  assert.deepEqual(deskNavCount([run(1)]), { text: '1', label: '1 item needs you' })
  assert.deepEqual(deskNavCount([run(1), session(2)]), { text: '2', label: '2 items need you' })
})

test('with no Project chosen every item is shown, else only that Project', () => {
  const items = [run(1), run(2, { project_id: 2 }), session(3, 2)]
  assert.equal(filterByProject(items, null).length, 3)
  assert.deepEqual(
    filterByProject(items, 2).map((item) => item.task_id),
    [20, 3],
  )
  assert.deepEqual(filterByProject(items, 9), [])
})

test('a Run row names its Task, Project, state, Track and Step, and opens its Run page', () => {
  const [row] = deskRows([run(7, { state: 'failed' })])
  assert.deepEqual(row, {
    key: 'run-7',
    taskTitle: 'Task 7',
    projectName: 'Mine',
    stateLabel: 'Failed',
    details: ['small Track', 'Step plan'],
    opens: { to: 'run', runId: 7 },
  })
})

test('an Asking Run says it has questions', () => {
  const [row] = deskRows([run(1, { state: 'asking', has_questions: true })])
  assert.equal(row.stateLabel, 'Has questions')
})

test('a Child Run is labelled with its Parent', () => {
  const [row] = deskRows([run(2, { parent_run_id: 1, parent_task_title: 'The big one' })])
  assert.ok(row.details.includes('Child of The big one'))
})

test('a Run with no Track or Step yet leaves them out', () => {
  const [row] = deskRows([run(1, { track: null, step_key: null })])
  assert.deepEqual(row.details, [])
})

test('a Session row opens its Terminal', () => {
  const [row] = deskRows([session(4)])
  assert.equal(row.stateLabel, 'Session: Needs input')
  assert.deepEqual(row.opens, { to: 'terminal', taskId: 4 })
})
