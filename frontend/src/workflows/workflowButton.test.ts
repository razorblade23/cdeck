import assert from 'node:assert/strict'
import { test } from 'node:test'
import { offersWorkflow, runLineTakesOffer } from './workflowButton.ts'

const columns = ['now', 'next', 'later'] as const

test('an unfinished Run’s line takes the place of the Card’s Start or Resume', () => {
  for (const column of columns) {
    for (const has_session of [false, null]) {
      assert.equal(runLineTakesOffer({ column, has_unfinished_run: true, has_session }), true)
    }
  }
})

test('it does not without an unfinished Run', () => {
  for (const column of columns) {
    for (const has_session of [false, true, null]) {
      assert.equal(runLineTakesOffer({ column, has_unfinished_run: false, has_session }), false)
    }
  }
})

test('a live Session wins over an unfinished Run', () => {
  for (const column of columns) {
    assert.equal(runLineTakesOffer({ column, has_unfinished_run: true, has_session: true }), false)
  }
})

test('a Task in Done keeps its Run line under the title', () => {
  for (const has_unfinished_run of [false, true]) {
    for (const has_session of [false, true, null]) {
      const task = { column: 'done' as const, has_unfinished_run, has_session }
      assert.equal(runLineTakesOffer(task), false)
    }
  }
})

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
