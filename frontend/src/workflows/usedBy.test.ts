import assert from 'node:assert/strict'
import { test } from 'node:test'
import { lastUsedBy, stepsUsing } from './usedBy.ts'
import { readStepTree } from './stepTree.ts'

const tree = readStepTree(`steps:
  - { id: plan, type: agent }
  - id: pick
    type: condition
    value: plan.outcome
    cases:
      ok:
        - { id: tell, type: notify, message: "{{ plan.outcome }}" }
  - { id: done, type: notify }
`).tree!

test('the Steps that read a Step are listed in the check\'s order, found anywhere in the tree', () => {
  const used = { plan: ['pick', 'tell'], pick: [], tell: [], done: [] }
  assert.deepEqual(
    stepsUsing(tree, used, 'plan').map((step) => step.id),
    ['pick', 'tell'],
  )
})

test('none read a Step the check has nothing for, or that none reads', () => {
  assert.deepEqual(stepsUsing(tree, { plan: [] }, 'plan'), [])
  assert.deepEqual(stepsUsing(tree, {}, 'plan'), [])
})

test('an id the tree no longer has is left out', () => {
  assert.deepEqual(
    stepsUsing(tree, { plan: ['gone', 'tell'] }, 'plan').map((step) => step.id),
    ['tell'],
  )
})

test('a check that answered replaces what is shown; one that did not, or could not read the text, leaves it', () => {
  const before = { plan: ['tell'] }
  assert.deepEqual(lastUsedBy(before, undefined), before)
  assert.deepEqual(lastUsedBy(before, { error: 'bad', used_by: {} }), before)
  assert.deepEqual(lastUsedBy(before, { error: null, used_by: { plan: [] } }), { plan: [] })
  assert.deepEqual(lastUsedBy(before, { error: 'bad', used_by: { plan: ['pick'] } }), {
    plan: ['pick'],
  })
})
