import assert from 'node:assert/strict'
import { test } from 'node:test'
import { taskNumber } from './taskNumber.ts'

test('a Task number is written T- and its id', () => {
  assert.equal(taskNumber(42), 'T-42')
})
