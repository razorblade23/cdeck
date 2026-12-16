import assert from 'node:assert/strict'
import { test } from 'node:test'
import { progressShare, progressText } from './childTasks.ts'

test('progress reads done over all Child Tasks, and nothing without any', () => {
  assert.equal(progressText({ child_progress: { done: 3, total: 8 } }), '3/8')
  assert.equal(progressText({ child_progress: null }), null)
})

test('the bar fills by the share of Child Tasks in Done, and is empty without any', () => {
  assert.equal(progressShare({ child_progress: { done: 2, total: 8 } }), 0.25)
  assert.equal(progressShare({ child_progress: { done: 0, total: 3 } }), 0)
  assert.equal(progressShare({ child_progress: null }), 0)
})
