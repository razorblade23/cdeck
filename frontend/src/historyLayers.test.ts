import assert from 'node:assert/strict'
import { test } from 'node:test'
import { layersWithEntry } from './historyLayers.ts'

const task = { fillsPage: true }
const dialog = { fillsPage: false }

test('on a phone back closes each thing open', () => {
  assert.equal(layersWithEntry([], 'full'), 0)
  assert.equal(layersWithEntry([dialog], 'full'), 1)
  assert.equal(layersWithEntry([task, dialog], 'full'), 2)
})

test('with the panel over the board back leaves the page', () => {
  assert.equal(layersWithEntry([task], 'over'), 0)
  assert.equal(layersWithEntry([task, dialog], 'over'), 0)
})

test('in a wide window back closes a Task that fills the page, after a dialog over it', () => {
  assert.equal(layersWithEntry([task], 'page'), 1)
  assert.equal(layersWithEntry([task, dialog], 'page'), 2)
})

test('in a wide window with no Task filling the page back is left alone', () => {
  assert.equal(layersWithEntry([], 'page'), 0)
  assert.equal(layersWithEntry([dialog], 'page'), 0)
})
