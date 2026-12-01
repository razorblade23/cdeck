import assert from 'node:assert/strict'
import { test } from 'node:test'
import { offersWorkflow } from './workflowButton.ts'

test('a Task in Now, Next or Later is offered the button', () => {
  for (const column of ['now', 'next', 'later'] as const) {
    assert.equal(offersWorkflow({ column }), true)
  }
})

test('a Task in Done is not', () => {
  assert.equal(offersWorkflow({ column: 'done' }), false)
})
