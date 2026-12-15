import assert from 'node:assert/strict'
import { test } from 'node:test'
import { pathNumbers, progressText } from './childTasks.ts'

test('the path names each level above, top first', () => {
  assert.deepEqual(pathNumbers({ ancestor_ids: [40, 41] }), ['T-40', 'T-41'])
  assert.deepEqual(pathNumbers({ ancestor_ids: [] }), [])
})

test('progress reads done over all Child Tasks, and nothing without any', () => {
  assert.equal(progressText({ child_progress: { done: 3, total: 8 } }), '3/8')
  assert.equal(progressText({ child_progress: null }), null)
})
