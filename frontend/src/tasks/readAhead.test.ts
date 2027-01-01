import assert from 'node:assert/strict'
import { test } from 'node:test'
import { type IntakeView, onEachOpening } from './readAhead.ts'

const wide: IntakeView = { hasIntake: true, narrow: false, tab: 'next', unfolded: false }
const phone: IntakeView = { ...wide, narrow: true }

/** How many times it was asked after each of the views. */
function asked(...views: IntakeView[]): number[] {
  let times = 0
  const seen = onEachOpening(() => times++)
  return views.map((view) => {
    seen(view)
    return times
  })
}

test('unfolding Intake in a wide window asks once per opening, and folded it asks nothing', () => {
  const unfolded = { ...wide, unfolded: true }
  assert.deepEqual(asked(wide, unfolded, unfolded, wide, unfolded), [0, 1, 1, 1, 2])
})

test('choosing the phone tab asks once per opening', () => {
  const chosen = { ...phone, tab: 'intake' }
  assert.deepEqual(asked(phone, chosen, chosen, phone, chosen), [0, 1, 1, 1, 2])
  // On the phone the tab alone says whether Intake is shown.
  assert.deepEqual(asked({ ...phone, unfolded: true }), [0])
})

test('coming from the Desk asks once, as soon as Intake has its Tasks', () => {
  // The Desk's line unfolds Intake and chooses its tab, perhaps before the board is read.
  for (const narrow of [false, true]) {
    const arrived = { hasIntake: false, narrow, tab: 'intake', unfolded: true }
    const read = { ...arrived, hasIntake: true }
    assert.deepEqual(asked(arrived, read, read), [0, 1, 1])
  }
})
