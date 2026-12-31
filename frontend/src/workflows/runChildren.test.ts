import assert from 'node:assert/strict'
import { test } from 'node:test'
import {
  buildsOn,
  canBegin,
  canRunChildren,
  chosenWorkflow,
  combinedSentence,
  leftOutLine,
  mergeChoice,
  mergeRefused,
  planChanged,
  planSummary,
  RESOLVE_HELP,
  RESOLVE_LABEL,
} from './runChildren.ts'
import type { LeftOutChild, PlannedChild, RunChildrenPlan } from './runChildren.ts'

const planned = (): PlannedChild => ({
  task_id: 1, task_number: 1,
  issue_number: null,
  title: 'x',
  body: '',
  comments: [],
  notes: [],
  labels: [],
  blocked_by: [],
  blocked_by_numbers: [],
})
const leftOut = (): LeftOutChild => ({ task_id: 2, task_number: 2, title: 'y', reason: 'done', message: 'z' })
const aPlan = (overrides: Partial<RunChildrenPlan> = {}): RunChildrenPlan => ({
  task_id: 1, task_number: 1,
  task_title: 'Parent',
  children: [],
  left_out: [],
  workflows: [],
  refusal: null,
  merge_unavailable: null,
  digest: 'd',
  ...overrides,
})

const child = (column: 'intake' | 'now' | 'next' | 'later' | 'done') => ({
  id: 1,
  number: 1,
  title: 'x',
  column,
  latest_run_state: null,
})

test('a Parent Task with an open Child Task offers Run children', () => {
  const base = { column: 'later' as const, has_unfinished_run: false }
  assert.equal(canRunChildren({ ...base, children: [child('later'), child('done')] }), true)
  assert.equal(canRunChildren({ ...base, children: [child('done')] }), false)
  assert.equal(canRunChildren({ ...base, children: [] }), false)
  assert.equal(canRunChildren({ ...base, children: [child('intake'), child('done')] }), false)
})

test('it is not offered in Done or while the Task has an unfinished Run', () => {
  const children = [child('later')]
  assert.equal(
    canRunChildren({ column: 'done', has_unfinished_run: false, children }),
    false,
  )
  assert.equal(
    canRunChildren({ column: 'later', has_unfinished_run: true, children }),
    false,
  )
})

test('the dialog starts on the picked Workflow if it is offered, else on the first', () => {
  const plan = { workflows: [{ id: 'a', name: 'A', description: null }, { id: 'b', name: 'B', description: null }] }
  assert.equal(chosenWorkflow(plan, 'b'), 'b')
  assert.equal(chosenWorkflow(plan, 'gone'), 'a')
  assert.equal(chosenWorkflow(plan, null), 'a')
  assert.equal(chosenWorkflow({ workflows: [] }, null), null)
})

test('what a Child Task builds on is named, or nothing', () => {
  assert.equal(buildsOn({ blocked_by_numbers: [] }), null)
  assert.equal(buildsOn({ blocked_by_numbers: [4, 7] }), 'Builds on T-4, T-7')
})

test('a Child Task left out is listed with its number, title and reason', () => {
  assert.equal(
    leftOutLine({ task_number: 3, title: 'Docs', message: 'It is in Done.' }),
    'T-3 Docs: It is in Done.',
  )
})

test('the summary counts what is carried out and what is left out', () => {
  assert.match(planSummary(aPlan({ children: [planned()] })), /^1 Child Task will/)
  assert.match(
    planSummary(aPlan({ children: [planned(), planned()], left_out: [leftOut()] })),
    /^2 Child Tasks will.* 1 left out\.$/,
  )
})

test('only a refused plan_changed is told from another failure', () => {
  assert.equal(planChanged({ reason: 'plan_changed' }), true)
  assert.equal(planChanged({ reason: 'nothing_to_run' }), false)
  assert.equal(planChanged(null), false)
})

test('it begins only from a plan with no refusal and a Workflow chosen', () => {
  const plan = aPlan()
  assert.equal(canBegin(plan, 'a'), true)
  assert.equal(canBegin(plan, null), false)
  assert.equal(canBegin(aPlan({ refusal: { reason: 'x', message: 'y' } }), 'a'), false)
  assert.equal(canBegin(undefined, 'a'), false)
})

test('Merge is unticked at first and carried only when ticked and possible', () => {
  const possible = { merge_unavailable: null }
  assert.deepEqual(mergeChoice(possible, false), {
    available: true,
    reason: null,
    checked: false,
  })
  assert.equal(mergeChoice(possible, true).checked, true)
})

test('Merge says why it cannot be chosen and is never sent then, ticked or not', () => {
  const plan = { merge_unavailable: { reason: 'switch_off', message: 'Turn the switch on.' } }
  assert.deepEqual(mergeChoice(plan, true), {
    available: false,
    reason: 'Turn the switch on.',
    checked: false,
  })
  assert.equal(mergeChoice(undefined, true).available, false)
})

test('the combined work is told as one Pull request only where there is a GitHub repo', () => {
  const without = (reason: string) => ({ merge_unavailable: { reason, message: 'm' } })
  assert.equal(
    combinedSentence(without('no_repo'), false),
    'The work is combined on the Parent Task’s branch, for you to review. You can then Merge it yourself.',
  )
  for (const plan of [{ merge_unavailable: null }, without('switch_off')])
    assert.match(combinedSentence(plan, false), /for you to review as one Pull request\.$/)
  assert.match(combinedSentence({ merge_unavailable: null }, true), /merged into the default branch/)
})

test('only merge_unavailable is told as a refused Merge', () => {
  assert.equal(mergeRefused({ reason: 'merge_unavailable' }), true)
  assert.equal(mergeRefused({ reason: 'plan_changed' }), false)
  assert.equal(mergeRefused(null), false)
})

test('the resolve checkbox names both uses and says a Child Run has no Gate', () => {
  assert.equal(RESOLVE_LABEL, 'Let an Agent resolve conflicts')
  assert.match(RESOLVE_HELP, /combining the children’s branches/)
  assert.match(RESOLVE_HELP, /Child Run meets one merging its blockers/)
  assert.match(RESOLVE_HELP, /Child Run’s Resolution has no Gate/)
  assert.match(RESOLVE_HELP, /Combine step a Gate follows/)
})
