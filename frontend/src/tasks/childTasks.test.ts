import assert from 'node:assert/strict'
import { test } from 'node:test'
import { parentChoices, pathNumbers, progressText } from './childTasks.ts'

test('the path names each level above, top first', () => {
  assert.deepEqual(pathNumbers({ ancestor_ids: [40, 41] }), ['T-40', 'T-41'])
  assert.deepEqual(pathNumbers({ ancestor_ids: [] }), [])
})

test('progress reads done over all Child Tasks, and nothing without any', () => {
  assert.equal(progressText({ child_progress: { done: 3, total: 8 } }), '3/8')
  assert.equal(progressText({ child_progress: null }), null)
})

test('a Task is offered no parent that is itself, below it or of another Project', () => {
  const board = [
    { id: 1, project_id: 1, ancestor_ids: [] },
    { id: 2, project_id: 1, ancestor_ids: [1] },
    { id: 3, project_id: 1, ancestor_ids: [1, 2] },
    { id: 4, project_id: 1, ancestor_ids: [] },
    { id: 5, project_id: 2, ancestor_ids: [] },
  ]
  assert.deepEqual(parentChoices({ id: 2, project_id: 1 }, board), [1, 4])
})
