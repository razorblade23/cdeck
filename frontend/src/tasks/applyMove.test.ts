import assert from 'node:assert/strict'
import type { Board } from './api.ts'
import { test } from 'node:test'
import { applyMove } from './applyMove.ts'

const card = (id: number, column: string, parent_id: number | null = null) =>
  ({ id, column, project_id: 1, parent_id }) as never

const board = (): Board =>
  ({
    now: [card(2, 'now', 1)],
    next: [card(1, 'next')],
    later: [],
    done: [card(3, 'done')],
    done_total: 30,
    blocked_total: 0,
  }) as unknown as Board

test('a Child Task moved out of Now is not drawn in Next: it goes back inside its parent', () => {
  const after = applyMove(board(), 1, 2, 'next', 0)
  assert.deepEqual(after.now, [])
  assert.deepEqual(
    after.next.map((t) => t.id),
    [1],
  )
})

test('a Child Task moved to Done leaves the board too', () => {
  const after = applyMove(board(), 1, 2, 'done', 0)
  assert.deepEqual(
    after.done.map((t) => t.id),
    [3],
  )
  assert.equal(after.done_total, 30, 'the total counts Cards, which it is not')
})

test('any other Task moved to Next is drawn there', () => {
  const after = applyMove(board(), 1, 1, 'now', 1)
  assert.deepEqual(
    after.now.map((t) => t.id),
    [2, 1],
  )
})

test("Done's total goes up at once as a Task enters it, and down as one leaves", () => {
  const entered = applyMove(board(), 1, 1, 'done', 5)
  assert.deepEqual(
    entered.done.map((t) => t.id),
    [1, 3],
  )
  assert.equal(entered.done_total, 31)
  const left = applyMove(entered, 1, 3, 'later', 0)
  assert.deepEqual(
    left.done.map((t) => t.id),
    [1],
  )
  assert.equal(left.done_total, 30)
})

test("a move that has nothing to do with Done, or stays in it, keeps Done's total", () => {
  assert.equal(applyMove(board(), 1, 1, 'later', 0).done_total, 30)
  assert.equal(applyMove(board(), 1, 3, 'done', 0).done_total, 30)
})
