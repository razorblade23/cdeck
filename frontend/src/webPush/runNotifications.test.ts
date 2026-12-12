import assert from 'node:assert/strict'
import { test } from 'node:test'
import { isOpenRunMessage } from './runNotifications.ts'

test('a message to open a Run needs a positive whole Run id', () => {
  assert.equal(isOpenRunMessage({ type: 'open-run', runId: 7 }), true)
  assert.equal(isOpenRunMessage({ type: 'open-run', runId: 0 }), false)
  assert.equal(isOpenRunMessage({ type: 'open-run', runId: '7' }), false)
  assert.equal(isOpenRunMessage({ type: 'open-terminal', taskId: 7 }), false)
  assert.equal(isOpenRunMessage(null), false)
})
