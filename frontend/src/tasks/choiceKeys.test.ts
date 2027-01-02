import assert from 'node:assert/strict'
import { test } from 'node:test'
import { choiceAfterKey } from './choiceKeys.ts'

const labels = ['Default (Opus)', 'Opus', 'Sonnet', 'Old Opus', 'Haiku']

test('the arrows move by one and stop at the ends', () => {
  assert.equal(choiceAfterKey('ArrowDown', 1, labels), 2)
  assert.equal(choiceAfterKey('ArrowDown', 4, labels), 4)
  assert.equal(choiceAfterKey('ArrowUp', 1, labels), 0)
  assert.equal(choiceAfterKey('ArrowUp', 0, labels), 0)
})

test('Home and End go to the ends', () => {
  assert.equal(choiceAfterKey('Home', 3, labels), 0)
  assert.equal(choiceAfterKey('End', 0, labels), 4)
})

test('a letter goes to the next choice that starts with it, going round', () => {
  assert.equal(choiceAfterKey('o', 0, labels), 1)
  assert.equal(choiceAfterKey('O', 1, labels), 3)
  assert.equal(choiceAfterKey('o', 3, labels), 1)
  assert.equal(choiceAfterKey('h', 4, labels), 4)
  assert.equal(choiceAfterKey('z', 2, labels), 2)
})

test('other keys are not the list’s', () => {
  for (const key of ['Tab', 'Escape', 'Enter', ' ', 'F2']) {
    assert.equal(choiceAfterKey(key, 0, labels), null)
  }
})
