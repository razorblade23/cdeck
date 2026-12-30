import assert from 'node:assert/strict'
import { test } from 'node:test'
import {
  evidencePlacement,
  headerRoom,
  panelPlacementForWidth,
  panesForWidth,
  pointInRect,
  terminalBarRoom,
} from './panes.ts'

test('one pane up to 600 px, two from 601 to 1199, three from 1200', () => {
  assert.equal(panesForWidth(320), 1)
  assert.equal(panesForWidth(600), 1)
  assert.equal(panesForWidth(601), 2)
  assert.equal(panesForWidth(1199), 2)
  assert.equal(panesForWidth(1200), 3)
  assert.equal(panesForWidth(2560), 3)
})

test('evidence is folded in the Run on a phone, a tab of the Run in two panes, a pane in three', () => {
  assert.equal(evidencePlacement(1, true), 'folded')
  assert.equal(evidencePlacement(2, true), 'tab')
  assert.equal(evidencePlacement(3, true), 'pane')
})

test('with no evidence there is nothing to fold or tab, but the third pane stays to say so', () => {
  assert.equal(evidencePlacement(1, false), 'none')
  assert.equal(evidencePlacement(2, false), 'none')
  assert.equal(evidencePlacement(3, false), 'pane')
})

test('the Task panel fills the window up to 600 px, lies over the board to 900, then takes its place', () => {
  assert.equal(panelPlacementForWidth(320), 'full')
  assert.equal(panelPlacementForWidth(600), 'full')
  assert.equal(panelPlacementForWidth(601), 'over')
  assert.equal(panelPlacementForWidth(900), 'over')
  assert.equal(panelPlacementForWidth(901), 'page')
  assert.equal(panelPlacementForWidth(1200), 'page')
})

test('a point is over a rect on its edges and inside, not outside', () => {
  const rect = { left: 10, right: 20, top: 0, bottom: 5 }
  assert.equal(pointInRect({ x: 10, y: 5 }, rect), true)
  assert.equal(pointInRect({ x: 15, y: 2 }, rect), true)
  assert.equal(pointInRect({ x: 9, y: 2 }, rect), false)
  assert.equal(pointInRect({ x: 15, y: 6 }, rect), false)
})

test("the Terminal page's bar gives up its words, then the plan limits, then the model", () => {
  const shown = (width: number) => {
    const { iconsOnly, limits, model, shortState } = terminalBarRoom(width)
    return [iconsOnly, limits, model, shortState]
  }
  assert.deepEqual(shown(1601), [false, 'all', true, false])
  assert.deepEqual(shown(1600), [true, 'own', true, false])
  assert.deepEqual(shown(1201), [true, 'own', true, false])
  assert.deepEqual(shown(1200), [true, 'none', true, false])
  assert.deepEqual(shown(801), [true, 'none', true, false])
  assert.deepEqual(shown(800), [true, 'none', false, true])
})

test('the header gives up space, then the icons beside words, with a mouse from 1060 px', () => {
  const room = (width: number) => headerRoom(width, false)
  assert.equal(room(1061), 'full')
  assert.equal(room(1060), 'tight')
  assert.equal(room(941), 'tight')
  assert.equal(room(940), 'words')
  assert.equal(room(601), 'words')
})

test('with touch input, where it has Capture idea too, sooner, and at last the wordmark', () => {
  const room = (width: number) => headerRoom(width, true)
  assert.equal(room(1200), 'full')
  assert.equal(room(1199), 'tight')
  assert.equal(room(1061), 'tight')
  assert.equal(room(1060), 'words')
  assert.equal(room(881), 'words')
  assert.equal(room(880), 'bare')
  assert.equal(room(601), 'bare')
})
