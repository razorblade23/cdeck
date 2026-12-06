import assert from 'node:assert/strict'
import { test } from 'node:test'
import { readOnChange } from './liveQueries.ts'

test("the editor's queries are left alone when the server says something changed", () => {
  assert.equal(readOnChange(['workflow-file', 'read', 'triage'], []), false)
  assert.equal(readOnChange(['workflow-file', 'check', 'triage', 'a: 1'], []), false)
  // The list of Workflows is read again.
  assert.equal(readOnChange(['workflows'], []), true)
})

test('queries under the other keys given are left alone too', () => {
  assert.equal(readOnChange(['comments', 1], ['comments']), false)
  assert.equal(readOnChange(['tasks'], ['comments']), true)
})
