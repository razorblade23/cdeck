import assert from 'node:assert/strict'
import { test } from 'node:test'
import { blockedLine, blockerChoices, blockerNames, openBlockers, unblockedFirst } from './blockers.ts'

const blocker = (id: number, column: 'later' | 'done', wontfix = false) => ({
  id,
  title: `t${id}`,
  column,
  wontfix,
})

test('only blockers outside Done are open', () => {
  const task = { blocked_by: [blocker(1, 'later'), blocker(2, 'done')] }
  assert.deepEqual(
    openBlockers(task).map((b) => b.id),
    [1],
  )
  assert.equal(blockerNames(openBlockers(task)), 'T-1 t1')
})

test('a Task is offered no blocker that is itself, above or below it, taken or of another Project', () => {
  const task = {
    id: 5,
    project_id: 1,
    ancestor_ids: [2],
    blocked_by: [blocker(3, 'later')],
    blocks: [blocker(4, 'later')],
  }
  const board = [
    { id: 1, project_id: 1, ancestor_ids: [] },
    { id: 2, project_id: 1, ancestor_ids: [] }, // its parent
    { id: 3, project_id: 1, ancestor_ids: [] }, // already a blocker
    { id: 4, project_id: 1, ancestor_ids: [] }, // waits on it
    { id: 5, project_id: 1, ancestor_ids: [2] },
    { id: 6, project_id: 1, ancestor_ids: [2, 5] }, // below it
    { id: 7, project_id: 2, ancestor_ids: [] },
    { id: 8, project_id: 1, ancestor_ids: [2] }, // a sibling
  ]
  assert.deepEqual(blockerChoices(task, board), [1, 8])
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
