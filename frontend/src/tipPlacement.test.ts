import { test } from 'node:test'
import assert from 'node:assert/strict'
import { tipPlacement } from './tipPlacement.ts'

const viewport = { width: 400, height: 800 }
const tip = { width: 100, height: 30 }

test('a tooltip is centred above what it explains', () => {
  const anchor = { left: 150, top: 200, width: 30, height: 30 }
  assert.deepEqual(tipPlacement(anchor, tip, viewport), { left: 115, top: 164, below: false })
})

test('a tooltip near the left edge stays inside the window', () => {
  const anchor = { left: 0, top: 200, width: 30, height: 30 }
  assert.equal(tipPlacement(anchor, tip, viewport).left, 8)
})

test('a tooltip near the right edge stays inside the window', () => {
  const anchor = { left: 380, top: 200, width: 20, height: 30 }
  assert.equal(tipPlacement(anchor, tip, viewport).left, 292)
})

test('a tooltip with no room above goes below', () => {
  const anchor = { left: 150, top: 10, width: 30, height: 30 }
  assert.deepEqual(tipPlacement(anchor, tip, viewport), { left: 115, top: 46, below: true })
})
