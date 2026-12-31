import assert from 'node:assert/strict'
import { test } from 'node:test'
import { blockedByNumbers, blockedLine, blockerNames, openBlockers, unblockedFirst } from './blockers.ts'

const blocker = (id: number, column: 'later' | 'done', wontfix = false) => ({
  id,
  number: id,
  title: `t${id}`,
  column,
  wontfix,
  in_intake: false,
})

test('only blockers outside Done are open', () => {
  const task = { blocked_by: [blocker(1, 'later'), blocker(2, 'done')] }
  assert.deepEqual(
    openBlockers(task).map((b) => b.id),
    [1],
  )
  assert.equal(blockerNames(openBlockers(task)), 'T-1 t1')
})

test('a Card names the open blockers by number alone', () => {
  assert.equal(blockedByNumbers({ blocked_by: [blocker(627, 'later')] }), 'Blocked by T-627')
  assert.equal(
    blockedByNumbers({ blocked_by: [blocker(627, 'later'), blocker(3, 'done'), blocker(631, 'later')] }),
    'Blocked by T-627, T-631',
  )
})

test('unblocked Child Tasks come first, each group keeping its order', () => {
  const kids = [{ id: 1 }, { id: 2 }, { id: 3 }, { id: 4 }]
  assert.deepEqual(
    unblockedFirst(kids, [1, 3]).map((k) => k.id),
    [2, 4, 1, 3],
  )
})

test('a Blocked Task says by what, and one freed by wontfix says so', () => {
  const blocked = { blocked: true, blocked_by: [blocker(1, 'later')], freed_by_wontfix: [] }
  assert.equal(blockedLine(blocked), 'Blocked by T-1 t1')
  const freed = { blocked: false, blocked_by: [blocker(1, 'done', true)], freed_by_wontfix: [1] }
  assert.equal(blockedLine(freed), 'Free: T-1 t1 was dropped as wontfix, not done')
  assert.equal(blockedLine({ blocked: false, blocked_by: [], freed_by_wontfix: [] }), null)
})

test('a blocker in Intake is named as such, as it is nowhere on the Board', () => {
  const blocked_by = [{ ...blocker(1, 'later'), in_intake: true }, blocker(2, 'later')]
  assert.equal(blockedByNumbers({ blocked_by }), 'Blocked by T-1 (in Intake), T-2')
  assert.equal(
    blockedLine({ blocked: true, blocked_by, freed_by_wontfix: [] }),
    'Blocked by T-1 (in Intake) t1, T-2 t2',
  )
})
