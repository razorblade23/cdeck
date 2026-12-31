import assert from 'node:assert/strict'
import { test } from 'node:test'
import {
  filterBoard,
  filteredCount,
  hasCard,
  labelsInUse,
  matchesLabels,
  staysPut,
  toggleLabel,
} from './labelFilter.ts'
import type { CardTask, ColumnName } from './api'

let nextId = 1
function task(
  column: ColumnName,
  labels: string[],
  extra: { id?: number; parent_id?: number; ancestor_ids?: number[]; project_id?: number } = {},
): CardTask {
  return {
    id: extra.id ?? nextId++,
    column,
    project_id: extra.project_id ?? 1,
    parent_id: extra.parent_id ?? null,
    ancestor_ids: extra.ancestor_ids ?? [],
    labels: labels.map((name) => ({ name })),
  } as unknown as CardTask
}
const board = (b: Partial<Record<ColumnName, CardTask[]>>) => ({
  now: [],
  next: [],
  later: [],
  done: [],
  ...b,
})
const ids = (tasks: CardTask[]) => tasks.map((t) => t.id)

test('a Task needs every chosen Label, whatever its case', () => {
  const t = task('next', ['Ready-For-Agent', 'bug'])
  assert.equal(matchesLabels(t, ['ready-for-agent', 'BUG']), true)
  assert.equal(matchesLabels(t, ['ready-for-agent', 'ui']), false)
  assert.equal(matchesLabels(t, []), true)
})

test('the choice lists the Project Labels once, Child Tasks included, in order', () => {
  const tasks = [
    task('next', ['Bug', 'ui']),
    task('later', ['bug'], { parent_id: 9 }),
    task('done', ['api'], { parent_id: 9 }),
    task('next', ['other'], { project_id: 2 }),
  ]
  assert.deepEqual(labelsInUse(tasks, 1), ['api', 'Bug', 'ui'])
})

test('choosing a chosen Label again takes it off', () => {
  assert.deepEqual(toggleLabel(['bug'], 'ui'), ['bug', 'ui'])
  assert.deepEqual(toggleLabel(['bug', 'ui'], 'BUG'), ['ui'])
})

test('a Card stays in its Column and a Card without the Labels is left out', () => {
  const a = task('next', ['x'])
  const b = task('next', [])
  const c = task('later', ['x'])
  const result = filterBoard(board({ next: [a, b], later: [c] }), ['x'])
  assert.deepEqual(ids(result.columns.next), [a.id])
  assert.deepEqual(ids(result.columns.later), [c.id])
  assert.deepEqual(result.totals, { now: 0, next: 2, later: 1, done: 0 })
})

test('a matching Open Child Task is shown in the Column of its topmost Parent Task', () => {
  const top = task('next', [], { id: 100 })
  const mid = task('later', [], { id: 101, parent_id: 100, ancestor_ids: [100] })
  const leaf = task('later', ['x'], { id: 102, parent_id: 101, ancestor_ids: [100, 101] })
  const result = filterBoard(board({ next: [top], later: [mid, leaf] }), ['x'])
  assert.deepEqual(ids(result.columns.next), [102])
  assert.deepEqual(ids(result.columns.later), [])
  assert.equal(result.cardless.has(102), true)
  // The totals take in the Child Tasks, so that no count says "3 of 1".
  assert.deepEqual(result.totals, { now: 0, next: 3, later: 0, done: 0 })
})

test('a Parent Task that does not match is not shown for a child that does', () => {
  const top = task('next', ['y'], { id: 100 })
  const kid = task('later', ['x'], { id: 101, parent_id: 100, ancestor_ids: [100] })
  const result = filterBoard(board({ next: [top], later: [kid] }), ['x'])
  assert.deepEqual(ids(result.columns.next), [101])
})

test('a matching Child Task comes right after its Parent Task, which shows too when it matches', () => {
  const first = task('next', ['x'], { id: 1 })
  const top = task('next', ['x'], { id: 2 })
  const last = task('next', ['x'], { id: 3 })
  const kid = task('later', ['x'], { id: 4, parent_id: 2, ancestor_ids: [2] })
  const result = filterBoard(board({ next: [first, top, last], later: [kid] }), ['x'])
  assert.deepEqual(ids(result.columns.next), [1, 2, 4, 3])
})

test('a Child Task in Done shows in Done, and one in Now is a Card', () => {
  const top = task('next', [], { id: 1 })
  const doneKid = task('done', ['x'], { id: 2, parent_id: 1, ancestor_ids: [1] })
  const nowKid = task('now', ['x'], { id: 3, parent_id: 1, ancestor_ids: [1] })
  const result = filterBoard(board({ next: [top], now: [nowKid], done: [doneKid] }), ['x'])
  assert.deepEqual(ids(result.columns.done), [2])
  assert.equal(result.cardless.has(2), true)
  assert.deepEqual(ids(result.columns.now), [3])
  assert.equal(result.cardless.has(3), false)
  assert.equal(result.totals.now, 1)
  assert.equal(result.totals.done, 1)
})

test('an open Child Task comes last in Later when its Parent Task is in Done or was not read', () => {
  const parent = task('done', [], { id: 900 })
  const card = task('later', ['x'])
  const underDone = task('later', ['x'], { parent_id: 900, ancestor_ids: [900] })
  const underUnread = task('later', ['x'], { parent_id: 901, ancestor_ids: [901] })
  const result = filterBoard(board({ later: [underDone, underUnread, card], done: [parent] }), ['x'])
  assert.deepEqual(ids(result.columns.later), [card.id, underDone.id, underUnread.id])
  assert.deepEqual(result.columns.done, [])
  assert.deepEqual(result.totals, { now: 0, next: 0, later: 3, done: 1 })
})

test('a count reads shown of all', () => {
  assert.equal(filteredCount(2, 9), '2 of 9')
})

test('an open Child Task has a Card in Later when its Parent Task is in Done, and nowhere else', () => {
  const under = (column: ColumnName, parent: ColumnName) =>
    ({
      ...task(column, [], { parent_id: 1 }),
      ancestors: [{ id: 1, title: 'p', column: parent }],
    }) as CardTask
  assert.equal(hasCard(under('later', 'done')), true)
  assert.equal(hasCard(under('later', 'next')), false)
  assert.equal(hasCard(under('done', 'done')), false)
  assert.equal(hasCard(under('now', 'next')), true)
  assert.equal(hasCard(task('later', [])), true)
  assert.equal(staysPut(under('later', 'done')), true)
  assert.equal(staysPut(under('now', 'done')), false)
})

test('a Task in Intake has a Card unless a Parent Task in Intake holds it', () => {
  const above = (column: 'intake' | 'next') => [{ id: 1, number: 1, title: 'Parent', column }]

  assert.equal(hasCard({ column: 'intake', parent_id: null, ancestors: [] }), true)
  assert.equal(hasCard({ column: 'intake', parent_id: 1, ancestors: above('next') }), true)
  assert.equal(hasCard({ column: 'intake', parent_id: 1, ancestors: above('intake') }), false)
})
