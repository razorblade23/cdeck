import assert from 'node:assert/strict'
import { test } from 'node:test'
import {
  failureLine,
  GATES_WAIT,
  leftOutLine,
  nextButton,
  nextButtonLabel,
  planChanged,
  planSummary,
  runLabel,
  tickedIds,
  waitLine,
  workflowLine,
} from './runNext.ts'
import type { RunNextPlan, RunNextTask } from './runNext.ts'

const planned = (overrides: Partial<RunNextTask> = {}): RunNextTask => ({
  task_id: 1, task_number: 1,
  issue_number: null,
  title: 'x',
  workflow_id: 'tri',
  workflow_name: 'Triage',
  rule_place: null,
  rule_name: null,
  waits: false,
  ...overrides,
})
const aPlan = (overrides: Partial<RunNextPlan> = {}): RunNextPlan => ({
  tasks: [],
  left_out: [],
  digest: 'd',
  ...overrides,
})

test('the button counts the Tasks that are not running and whose Run would begin', () => {
  const cards = [
    { id: 1, has_unfinished_run: false },
    { id: 2, has_unfinished_run: true },
    { id: 3, has_unfinished_run: false },
  ]
  const picks = [
    { task_id: 1, task_number: 1, workflow_id: 'tri' },
    { task_id: 3, task_number: 3, workflow_id: null },
  ]
  assert.deepEqual(nextButton(cards, picks), { count: 1, reason: null })
  assert.deepEqual(nextButton(cards, undefined), { count: 2, reason: null })
})

test('the button is disabled with a reason where nothing can run', () => {
  assert.equal(nextButton([], []).reason, 'Next has no Tasks.')
  const stuck = nextButton([{ id: 1, has_unfinished_run: true }], [])
  assert.equal(stuck.count, 0)
  assert.match(stuck.reason ?? '', /No Task in Next can be run/)
})

test('the labels carry the count', () => {
  assert.equal(nextButtonLabel(3), '▷ Run Next (3)')
  assert.equal(nextButtonLabel(0), '▷ Run Next')
  assert.equal(runLabel(1), 'Run 1 Task')
  assert.equal(runLabel(2), 'Run 2 Tasks')
})

test('every listed Task is ticked until unticked, and they go in the plan order', () => {
  const plan = aPlan({ tasks: [planned({ task_id: 5, task_number: 5 }), planned({ task_id: 2, task_number: 2 }), planned({ task_id: 9, task_number: 9 })] })
  assert.deepEqual(tickedIds(plan, new Set()), [5, 2, 9])
  assert.deepEqual(tickedIds(plan, new Set([2])), [5, 9])
  assert.deepEqual(tickedIds(plan, new Set([2, 5, 9, 11])), [])
  assert.deepEqual(tickedIds(undefined, new Set()), [])
})

test('a row names its Workflow, the rule that chose it, and that it waits', () => {
  assert.equal(workflowLine(planned()), 'Triage (not triaged yet)')
  assert.equal(
    workflowLine(planned({ workflow_name: 'Small flow', rule_name: 'small', rule_place: 2 })),
    'Small flow (rule 3, small)',
  )
  assert.equal(waitLine(planned()), null)
  assert.equal(waitLine(planned({ waits: true })), 'Will wait for its blockers')
})

test('a left-out Task gives its number, title and reason', () => {
  assert.equal(
    leftOutLine({ task_number: 7, title: 'y', message: 'It has an unfinished Run.' }),
    'T-7 y: It has an unfinished Run.',
  )
})

test('every reason a Task is left out reads as its own line, in the words of its Card', () => {
  const messages = [
    'This Task is on the human Track, which runs no Workflow.',
    'It is a Parent Task with Child Tasks: Run children carries those out.',
  ]
  assert.deepEqual(
    messages.map((message, i) => leftOutLine({ task_number: i + 1, title: 't', message })),
    [
      'T-1 t: This Task is on the human Track, which runs no Workflow.',
      'T-2 t: It is a Parent Task with Child Tasks: Run children carries those out.',
    ],
  )
})

test('a Parent Task is not counted by the button', () => {
  const cards = [
    { id: 1, has_unfinished_run: false, child_progress: { done: 1, total: 2 } },
    { id: 2, has_unfinished_run: false, child_progress: null },
    { id: 3, has_unfinished_run: false },
  ]
  assert.equal(nextButton(cards, undefined).count, 2)
  assert.match(nextButton(cards.slice(0, 1), undefined).reason ?? '', /No Task in Next can be run/)
})

test('the summary counts what is run and what is left out', () => {
  const one = aPlan({ tasks: [planned()] })
  assert.match(planSummary(one), /^1 Task in Next/)
  assert.doesNotMatch(planSummary(one), /left out/)
  const out = aPlan({
    tasks: [planned(), planned({ task_id: 2, task_number: 2 })],
    left_out: [{ task_id: 3, task_number: 3, title: 'z', reason: 'unfinished_run', message: 'm' }],
  })
  assert.match(planSummary(out), /^2 Tasks in Next/)
  assert.match(planSummary(out), /1 left out\.$/)
  assert.match(GATES_WAIT, /wait for you/)
})

test('a plan_changed refusal is told from any other', () => {
  assert.equal(planChanged({ reason: 'plan_changed' }), true)
  assert.equal(planChanged({ reason: 'invalid_input' }), false)
  assert.equal(planChanged(null), false)
})

test('a partial failure names the Task that failed and how many began', () => {
  const failed = { task_id: 4, task_number: 4, title: 'second', reason: 'r', message: 'It can’t run.' }
  assert.equal(failureLine({ runs: [], failed: null }), null)
  assert.match(failureLine({ runs: [], failed }) ?? '', /^None began\. T-4 second could not begin: It can’t run\./)
  const line = failureLine({ runs: [{} as never, {} as never], failed }) ?? ''
  assert.match(line, /^2 began\./)
  assert.match(line, /not begun\.$/)
})
