import assert from 'node:assert/strict'
import { test } from 'node:test'
import { movableColumns } from './moveColumns.ts'

test('a Task without a parent is offered every Column', () => {
  for (const column of ['now', 'next', 'later', 'done'] as const) {
    assert.deepEqual(movableColumns({ column, parent_id: null }), ['now', 'next', 'later', 'done'])
  }
})

test('an Open Child Task is not offered Next', () => {
  assert.deepEqual(movableColumns({ column: 'later', parent_id: 3 }), ['now', 'later', 'done'])
  assert.deepEqual(movableColumns({ column: 'next', parent_id: 3 }), ['now', 'later', 'done'])
})

test('a Child Task in Now or Done is offered every Column', () => {
  for (const column of ['now', 'done'] as const) {
    assert.deepEqual(movableColumns({ column, parent_id: 3 }), ['now', 'next', 'later', 'done'])
  }
})
