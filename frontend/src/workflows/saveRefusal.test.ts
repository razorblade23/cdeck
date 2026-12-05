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
