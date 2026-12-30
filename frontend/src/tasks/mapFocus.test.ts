import assert from 'node:assert/strict'
import { test } from 'node:test'
import { focusOnClose, mapButton, sameButton } from './mapFocus.ts'

// The words on the buttons of each item, its title first.
const items: Record<number, string[]> = {
  1: ['T-1 Spec', 'T-2', 'T-3', 'T-2'],
  2: ['T-2 Build'],
  3: ['T-3 Ship', 'T-1'],
}
const textsOf = (map: Record<number, string[]>) => (taskId: number) => map[taskId] ?? []

test('a button is found again after its item is drawn anew', () => {
  assert.equal(sameButton(['T-1 Spec', 'T-3', 'T-2'], mapButton(1, items[1], 2)), 1)
})

test('of two buttons with the same number, the one pressed is found', () => {
  assert.equal(sameButton(items[1], mapButton(1, items[1], 3)), 3)
  assert.equal(sameButton(items[1], mapButton(1, items[1], 1)), 1)
})

test('where one of two buttons with the same number has gone, the other is found', () => {
  assert.equal(sameButton(['T-1 Spec', 'T-2'], mapButton(1, items[1], 3)), 1)
})

test('where a button has gone its item is found by the title, and without an item nothing', () => {
  assert.equal(sameButton(['T-1 Spec', 'T-3'], mapButton(1, items[1], 1)), 0)
  assert.equal(sameButton([], mapButton(1, items[1], 1)), null)
})

test('closing gives the focus back to the number pressed, however many Tasks were gone through', () => {
  const pressed = mapButton(1, items[1], 3)
  for (const closed of [2, 3]) {
    assert.deepEqual(focusOnClose(textsOf(items), { pressed, closed, firstOpened: 2 }), {
      taskId: 1,
      index: 3,
    })
  }
})

test('without the number, closing uses the item it was in, then that of the opened Task', () => {
  const opened = { pressed: mapButton(1, items[1], 1), closed: 2, firstOpened: 2 }
  assert.deepEqual(focusOnClose(textsOf({ ...items, 1: ['T-1 Spec'] }), opened), {
    taskId: 1,
    index: 0,
  })
  assert.deepEqual(focusOnClose(textsOf({ 2: items[2] }), opened), { taskId: 2, index: 0 })
  assert.equal(focusOnClose(textsOf({}), opened), null)
})

test('a Task not opened from a number gives the focus to its item, else to the first opened', () => {
  const opened = { pressed: null, closed: 3, firstOpened: 2 }
  assert.deepEqual(focusOnClose(textsOf(items), opened), { taskId: 3, index: 0 })
  assert.deepEqual(focusOnClose(textsOf({ 2: items[2] }), opened), { taskId: 2, index: 0 })
})
