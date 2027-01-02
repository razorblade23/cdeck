import assert from 'node:assert/strict'
import { test } from 'node:test'

import { saveBarState } from './saveBarState.ts'

const untouched = {
  unsaved: false,
  draftOpened: false,
  opening: false,
  saving: false,
  saved: false,
  refused: false,
}
const bar = (form: Partial<typeof untouched>) => {
  const { canSave, words, canCancel } = saveBarState({ ...untouched, ...form })
  return [canSave, words, canCancel]
}

test('with nothing changed there is nothing to save, and nothing is said', () => {
  assert.deepEqual(bar({}), [false, null, false])
})

test('a change is said, and can be saved or dropped', () => {
  assert.deepEqual(bar({ unsaved: true }), [true, 'unsaved', true])
  // One made after a save, or while it was under way, too.
  assert.deepEqual(bar({ unsaved: true, saved: true }), [true, 'unsaved', true])
})

test('while it saves, nothing can be pressed or is said', () => {
  assert.deepEqual(bar({ unsaved: true, saving: true }), [false, null, false])
  assert.deepEqual(bar({ saved: true, draftOpened: true, saving: true }), [false, null, false])
})

test('once saved it says so', () => {
  assert.deepEqual(bar({ saved: true }), [false, 'saved', false])
})

test('a refused save leaves the change unsaved, and its reason standing', () => {
  const refused = { ...untouched, unsaved: true, refused: true }
  assert.deepEqual(bar(refused), [true, 'unsaved', true])
  assert.equal(saveBarState(refused).refusalOver, false)
})

test('a refused change undone by hand is over, and is not called saved', () => {
  const undone = { ...untouched, saved: true, refused: true }
  assert.deepEqual(bar(undone), [false, null, false])
  assert.equal(saveBarState(undone).refusalOver, true)
})

test('an opened Draft that changes nothing can be saved or dropped, and is no unsaved change', () => {
  assert.deepEqual(bar({ draftOpened: true }), [true, null, true])
  assert.deepEqual(bar({ draftOpened: true, saved: true }), [true, null, true])
})

test('while a Draft is being opened nothing is saved', () => {
  assert.deepEqual(bar({ unsaved: true, opening: true }), [false, 'unsaved', true])
})
