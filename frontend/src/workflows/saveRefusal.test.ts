import assert from 'node:assert/strict'
import { test } from 'node:test'
import { ApiError } from '../api/client.ts'
import { saveRefusal } from './saveRefusal.ts'

test('a file changed on disk offers to overwrite', () => {
  const error = new ApiError(409, 'The file has changed on disk.', 'file_changed')
  assert.deepEqual(saveRefusal(error, {}), {
    kind: 'changed',
    message: 'The file has changed on disk.',
    retry: { overwrite: true },
  })
})

test('an invalid Workflow shows its error and offers to save anyway', () => {
  const error = new ApiError(422, 'The Workflow is not valid.', 'invalid_workflow', {
    error: "Step id 'a' is used more than once.",
  })
  assert.deepEqual(saveRefusal(error, {}), {
    kind: 'invalid',
    message: "Step id 'a' is used more than once.",
    retry: { save_anyway: true },
  })
})

test('saving anyway keeps what was agreed to before', () => {
  const error = new ApiError(422, 'The Workflow is not valid.', 'invalid_workflow', {
    error: 'No.',
  })
  assert.deepEqual(saveRefusal(error, { overwrite: true }).retry, {
    overwrite: true,
    save_anyway: true,
  })
})

test('a widening save lists what changed and offers to confirm it', () => {
  const error = new ApiError(409, 'The save widens a Grant.', 'unconfirmed_widening', {
    changes: ["Grant 'net' is added.", 'The Trigger is switched on.'],
  })
  assert.deepEqual(saveRefusal(error, { save_anyway: true }), {
    kind: 'widening',
    message: 'The save widens a Grant.',
    changes: ["Grant 'net' is added.", 'The Trigger is switched on.'],
    retry: { save_anyway: true, confirm_widening: true },
  })
})

// What was listed was against the file as it was then.
test('a file changed on disk since confirming has to be confirmed again', () => {
  const error = new ApiError(409, 'Changed.', 'file_changed')
  assert.deepEqual(saveRefusal(error, { save_anyway: true, confirm_widening: true }).retry, {
    save_anyway: true,
    overwrite: true,
  })
})

test('any other failure only says why', () => {
  assert.deepEqual(saveRefusal(new ApiError(409, 'No space left.', 'write_failed'), {}), {
    kind: 'failed',
    message: 'No space left.',
    retry: null,
  })
  assert.deepEqual(saveRefusal(new TypeError('Failed to fetch'), {}), {
    kind: 'failed',
    message: 'Failed to fetch',
    retry: null,
  })
})
