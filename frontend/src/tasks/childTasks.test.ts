import assert from 'node:assert/strict'
import { test } from 'node:test'
import { isOpenChild, progressShare, progressText, progressWords } from './childTasks.ts'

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
