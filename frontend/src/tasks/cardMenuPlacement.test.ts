import assert from 'node:assert/strict'
import { test } from 'node:test'
import { cardMenuPlacement } from './cardMenuPlacement.ts'

const bounds = { left: 8, right: 382, top: 8, bottom: 700 }
const button = (right: number, top: number) => ({ left: right - 34, right, top, bottom: top + 44 })

test('a menu opens under its button, ending at its right edge', () => {
  assert.deepEqual(cardMenuPlacement(button(370, 100), { width: 200, height: 180 }, bounds), {
    up: false,
    shift: 0,
    maxHeight: 552,
  })
})

test('a menu wider than the room to its left moves right, to stay inside', () => {
  const { shift } = cardMenuPlacement(button(120, 100), { width: 200, height: 180 }, bounds)
  assert.equal(120 - 200 + shift, bounds.left)
})

test('a menu whose button is past the right edge moves left', () => {
  const { shift } = cardMenuPlacement(button(400, 100), { width: 200, height: 180 }, bounds)
  assert.equal(shift, -18)
})

test('a menu opens upwards where there is no room below and more above', () => {
  const last = cardMenuPlacement(button(370, 600), { width: 200, height: 180 }, bounds)
  assert.deepEqual(last, { up: true, shift: 0, maxHeight: 588 })
})

test('a menu too tall for either side takes the larger, and is no taller than it', () => {
  const tall = { width: 200, height: 2000 }
  assert.equal(cardMenuPlacement(button(370, 100), tall, bounds).up, false)
  assert.equal(cardMenuPlacement(button(370, 100), tall, bounds).maxHeight, 552)
  assert.equal(cardMenuPlacement(button(370, 500), tall, bounds).up, true)
})

test('a menu that can unfold is not squeezed in under its button', () => {
  const small = { width: 200, height: 120 }
  assert.equal(cardMenuPlacement(button(370, 500), small, bounds).up, false)
  assert.equal(cardMenuPlacement(button(370, 500), small, bounds, true).up, true)
})
