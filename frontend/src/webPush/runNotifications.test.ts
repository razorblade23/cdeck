import assert from 'node:assert/strict'
import { test } from 'node:test'
import { isOpenRunMessage, runIdOfSearch } from './runNotifications.ts'

test('a message to open a Run needs a positive whole Run id', () => {
  assert.equal(isOpenRunMessage({ type: 'open-run', runId: 7 }), true)
  assert.equal(isOpenRunMessage({ type: 'open-run', runId: 0 }), false)
  assert.equal(isOpenRunMessage({ type: 'open-run', runId: '7' }), false)
  assert.equal(isOpenRunMessage({ type: 'open-terminal', taskId: 7 }), false)
  assert.equal(isOpenRunMessage(null), false)
})

test('the address of a new window names the Run to open', () => {
  assert.equal(runIdOfSearch('?run=12'), 12)
  assert.equal(runIdOfSearch(''), null)
  assert.equal(runIdOfSearch('?run=abc'), null)
  assert.equal(runIdOfSearch('?run=0'), null)
  assert.equal(runIdOfSearch('?run=-3'), null)
})
