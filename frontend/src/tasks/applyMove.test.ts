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
    done: [],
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
  assert.deepEqual(after.done, [])
})

test('any other Task moved to Next is drawn there', () => {
  const after = applyMove(board(), 1, 1, 'now', 1)
  assert.deepEqual(
    after.now.map((t) => t.id),
    [2, 1],
  )
})
