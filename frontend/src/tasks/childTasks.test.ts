import assert from 'node:assert/strict'
import { test } from 'node:test'
import { runStateCounts, isOpenChild, progressShare, progressText, progressWords } from './childTasks.ts'

test('progress reads done over all Child Tasks, and nothing without any', () => {
  assert.equal(progressText({ child_progress: { done: 3, total: 8 } }), '3/8')
  assert.equal(progressText({ child_progress: null }), null)
})

test('the bar fills by the share of Child Tasks in Done, and is empty without any', () => {
  assert.equal(progressShare({ child_progress: { done: 2, total: 8 } }), 0.25)
  assert.equal(progressShare({ child_progress: { done: 0, total: 3 } }), 0)
  assert.equal(progressShare({ child_progress: null }), 0)
})

test('a Child Task in Intake is not an open one', () => {
  assert.equal(isOpenChild({ column: 'later' }), true)
  assert.equal(isOpenChild({ column: 'now' }), true)
  assert.equal(isOpenChild({ column: 'done' }), false)
  assert.equal(isOpenChild({ column: 'intake' }), false)
})

test('the Child Tasks heading counts those in Intake apart where none counts', () => {
  const inIntake = { column: 'intake' as const }
  assert.equal(progressWords({ child_progress: { done: 1, total: 2 }, children: [] }), '1/2 done')
  assert.equal(progressWords({ child_progress: null, children: [inIntake, inIntake] as never }), '2 in Intake')
})

// T-1247: a Completed Child Run leaves its Child Task open until the merge, so `0/3 done` alone hid it.
test('how far a Parent Task is counts its open Child Tasks whose Run Completed', () => {
  const child = (column: string, latest_run_state: string) => ({ column, latest_run_state })
  const children = [
    child('later', 'completed'),
    child('later', 'completed'),
    child('now', 'completed'),
    child('later', 'running'),
  ]
  const words = progressWords({ child_progress: { done: 0, total: 4 }, children: children as never })
  assert.match(words, /\b3 completed\b/i)
})

test('a Completed Run is not counted for a Child Task in Done or Intake, and none adds nothing', () => {
  const child = (column: string, latest_run_state: string | null) => ({ column, latest_run_state })
  const words = (...children: ReturnType<typeof child>[]) =>
    progressWords({ child_progress: { done: 1, total: 2 }, children: children as never })
  assert.equal(words(child('done', 'completed'), child('intake', 'completed')), '1/2 done')
  assert.equal(words(child('later', 'cancelled'), child('later', null)), '1/2 done')
  assert.equal(words(child('done', 'completed'), child('later', 'completed')), '1/2 done · 1 completed')
})

test('while the Parent Task has an unfinished Run, its open Child Tasks are counted by Run state', () => {
  const child = (column: string, latest_run_state: string | null) => ({ column, latest_run_state })
  const children = [
    child('later', 'completed'),
    child('later', 'queued'),
    child('now', 'running'),
    child('later', 'queued'),
    child('later', null),
    child('done', 'completed'),
    child('intake', 'failed'),
  ] as never
  assert.deepEqual(runStateCounts({ has_unfinished_run: true, children }), [
    { label: 'Running', tone: 'active', count: 1 },
    { label: 'Queued', tone: 'quiet', count: 2 },
    { label: 'Completed', tone: 'done', count: 1 },
  ])
  assert.equal(runStateCounts({ has_unfinished_run: false, children }), null)
  const without = [child('later', null), child('done', 'completed')] as never
  assert.equal(runStateCounts({ has_unfinished_run: true, children: without }), null)
})
