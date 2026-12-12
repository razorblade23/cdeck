import assert from 'node:assert/strict'
import { test } from 'node:test'
import { evidencePlacement, panesForWidth } from './panes.ts'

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
