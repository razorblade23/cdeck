import assert from 'node:assert/strict'
import { test } from 'node:test'
import { offersWorkflow } from './workflowButton.ts'

test('a Task in Now, Next or Later with no unfinished Run is offered the button', () => {
  for (const column of ['now', 'next', 'later'] as const) {
    assert.equal(offersWorkflow({ column, has_unfinished_run: false }), true)
  }
})

test('a Task in Done is not', () => {
  assert.equal(offersWorkflow({ column: 'done', has_unfinished_run: false }), false)
})

test('a Task with an unfinished Run is not, whatever its Column', () => {
  for (const column of ['now', 'next', 'later', 'done'] as const) {
    assert.equal(offersWorkflow({ column, has_unfinished_run: true }), false)
  }
})
