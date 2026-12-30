import assert from 'node:assert/strict'
import { test } from 'node:test'
import {
  clearSent,
  forgetRunDrafts,
  keepRunDraft,
  runDraft,
  steerDraftName,
  subscribeRunDrafts,
  withoutSent,
} from './runDrafts.ts'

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

test('what was sent leaves a draft, and what was typed after it stays', () => {
  assert.equal(withoutSent('go', 'go'), '')
  assert.equal(withoutSent('  go \n', 'go'), '')
  assert.equal(withoutSent('go and test it', 'go'), 'and test it')
  assert.equal(withoutSent(' go\n\nthen stop ', 'go'), 'then stop ')
  // Edited in another way: nothing typed may be lost.
  assert.equal(withoutSent('google it', 'go'), 'google it')
  assert.equal(withoutSent('now go', 'go'), 'now go')
  assert.equal(withoutSent('g', 'go'), 'g')
})

test('a sent message leaves the kept draft, and subscribers hear', () => {
  let heard = 0
  const unsubscribe = subscribeRunDrafts(() => heard++)
  keepRunDraft(3, steerDraftName(7), 'go on')
  assert.equal(heard, 1)
  clearSent(3, steerDraftName(7), 'go on')
  assert.equal(runDraft(3, steerDraftName(7)), '')
  assert.equal(heard, 2)
  unsubscribe()
  keepRunDraft(3, steerDraftName(7), 'more')
  assert.equal(heard, 2)
  forgetRunDrafts(3)
})

test('no draft is created for a page that was left', () => {
  forgetRunDrafts(4)
  clearSent(4, steerDraftName(7), 'go on')
  assert.equal(runDraft(4, steerDraftName(7)), undefined)
})
