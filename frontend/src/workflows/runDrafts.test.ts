import assert from 'node:assert/strict'
import { test } from 'node:test'
import { forgetRunDrafts, keepRunDraft, runDraft } from './runDrafts.ts'

test('a draft is kept by its Run and name until the Run is left', () => {
  keepRunDraft(1, 'note', 'typed')
  keepRunDraft(1, 'steer', 'go on')
  keepRunDraft(2, 'note', 'another Run')
  assert.equal(runDraft(1, 'note'), 'typed')
  assert.equal(runDraft(1, 'steer'), 'go on')
  assert.equal(runDraft(1, 'limits'), undefined)
  forgetRunDrafts(1)
  assert.equal(runDraft(1, 'note'), undefined)
  assert.equal(runDraft(2, 'note'), 'another Run')
})
