import assert from 'node:assert/strict'
import { test } from 'node:test'
import { backupMessage } from './backupMessage.ts'

test('a failed backup is reported with its reason', () => {
  assert.equal(
    backupMessage({ reason: 'No space left on device' }),
    'The last backup of the database failed: No space left on device',
  )
})

test('nothing is said while the last backup worked, or before it is known', () => {
  assert.equal(backupMessage(null), null)
  assert.equal(backupMessage(undefined), null)
})
