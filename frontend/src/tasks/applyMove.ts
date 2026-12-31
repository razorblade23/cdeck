import type { Board, CardTask, BoardColumnName } from './api'
import { COLUMN_NAMES } from './columns.ts'

/** The board as it will look after a move; mirrors the server's rule (past the end means the bottom). */
export function applyMove(
  board: Board,
  projectId: number,
  taskId: number,
  column: BoardColumnName,
  position: number,
): Board {
  const cards: Record<BoardColumnName, CardTask[]> = board
  const task = COLUMN_NAMES.flatMap((name) => cards[name]).find((t) => t.id === taskId)
  if (!task) return board
  // Another Project's Now card leaving Now would be drawn in this board's column: leave the
  // board alone and let the refetch show where it went.
  if (task.project_id !== projectId && column !== 'now') return board
  const next = { ...cards }
  for (const name of COLUMN_NAMES) next[name] = cards[name].filter((t) => t.id !== taskId)
  // A Child Task has a Card only in Now: leaving it, it goes back inside its Parent Task.
  if (task.parent_id != null && column !== 'now') return { ...board, ...next } as Board
  // Done's total counts Cards, so what a Child Task does, above, leaves it as it is.
  const entered = Number(column === 'done') - Number(task.column === 'done')
  const done_total = board.done_total + (task.parent_id == null ? entered : 0)
  const target = [...next[column]]
  // Done is ordered by finish time, not by position: a newly finished Task goes on top, and a
  // reorder within Done changes nothing.
  const insertAt = column === 'done' ? 0 : Math.min(position, target.length)
  if (column === 'done' && task.column === 'done') return board
  target.splice(insertAt, 0, { ...task, column })
  next[column] = target
  return { ...board, ...next, done_total } as Board
}
