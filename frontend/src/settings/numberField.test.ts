import assert from 'node:assert/strict'
import { test } from 'node:test'

import { isTypedUnsaved, localCapRefusal, onLeave } from './numberField.ts'

test('what is typed is unsaved while it is another number than the saved one', () => {
  assert.equal(isTypedUnsaved(null, 70), false)
  assert.equal(isTypedUnsaved('7', 70), true)
  assert.equal(isTypedUnsaved('70', 70), false)
  assert.equal(isTypedUnsaved('070', 70), false)
})

test('an emptied field is unsaved, and is not 0', () => {
  assert.equal(isTypedUnsaved('', 0), true)
  assert.equal(onLeave(' ', 0, null), 'send')
})

test('leaving the field sends what was typed, and nothing where it is the saved number', () => {
  assert.equal(onLeave(null, 1, null), 'nothing')
  assert.equal(onLeave('12', 1, null), 'send')
  assert.equal(onLeave('1', 1, null), 'forget')
})

test('Enter and then leaving sends it once', () => {
  assert.equal(onLeave('12', 1, 12), 'nothing')
  assert.equal(onLeave('', 1, NaN), 'nothing')
  assert.equal(onLeave('123', 1, 12), 'send')
  // Back to the saved number while another is on its way.
  assert.equal(onLeave('1', 1, 12), 'send')
})

test('the cap on local Attempts is a whole number from 1, with no highest', () => {
  for (const cap of [0, -1, 1.5, NaN]) assert.equal(typeof localCapRefusal(cap), 'string', `${cap}`)
  for (const cap of [1, 12, 5000]) assert.equal(localCapRefusal(cap), null)
})
