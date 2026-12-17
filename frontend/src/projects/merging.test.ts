import assert from 'node:assert/strict'
import { test } from 'node:test'
import { methodChoice, methodWords } from './merging.ts'

const values = (saved: string, allowed: string[], asked = true) =>
  methodChoice(saved, allowed, asked).options.map((o) => o.value)

test('every allowed method is offered, in the usual order', () => {
  assert.deepEqual(values('merge', ['rebase', 'squash', 'merge']), ['merge', 'squash', 'rebase'])
  assert.deepEqual(values('squash', ['squash', 'rebase']), ['squash', 'rebase'])
})

test('a saved method that is still allowed has no note', () => {
  const choice = methodChoice('squash', ['squash', 'rebase'], true)
  assert.equal(choice.savedNotAllowed, false)
  assert.equal(choice.note, null)
})

test('a saved method that is no longer allowed is still shown, as such, and the user is told', () => {
  const choice = methodChoice('merge', ['squash', 'rebase'], true)
  assert.deepEqual(
    choice.options.map((o) => o.value),
    ['merge', 'squash', 'rebase'],
  )
  assert.equal(choice.options[0]?.label, 'Merge commit (no longer allowed)')
  assert.equal(choice.savedNotAllowed, true)
  assert.match(choice.note ?? '', /no longer allows merge commit/)
  assert.match(choice.note ?? '', /starts at squash and merge/)
})

test('where GitHub could not be asked all three are offered and the user is told', () => {
  const choice = methodChoice('merge', ['merge', 'squash', 'rebase'], false)
  assert.equal(choice.options.length, 3)
  assert.equal(choice.savedNotAllowed, false)
  assert.match(choice.note ?? '', /could not be asked/)
})

test('a method is named in words, as the Merge dialog says it', () => {
  assert.equal(methodWords('merge'), 'Merge commit')
  assert.equal(methodWords('squash'), 'Squash and merge')
  assert.equal(methodWords('other'), 'other')
})
