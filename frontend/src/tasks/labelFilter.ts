import type { BoardColumnName, CardTask } from './api'
import { COLUMN_NAMES } from './columns.ts'
import { hasLabel } from './labels.ts'

type Filterable = Pick<CardTask, 'id' | 'column' | 'parent_id' | 'ancestor_ids' | 'ancestors' | 'labels'> & {
  project_id: number
}

/** Whether a Task stored in Intake has a Card there: one inside a Parent Task in Intake has none. */
export function hasIntakeCard(task: Pick<CardTask, 'ancestors'>): boolean {
  return task.ancestors?.at(-1)?.column !== 'intake'
}

/** The order key that puts a Task without a Card right after the one in place `at`, after others
 * put there before it: `index` is its own place among the Tasks. */
export function keyAfter(at: number, index: number): number {
  return at + 0.5 + index / 1e6
}

/**
 * Whether a Task has a Card of its own: a Child Task has one only in Now, or in Later when its
 * Parent Task is in Done, as it is not inside it then and would be hidden for good.
 */
export function hasCard(task: Pick<CardTask, 'column' | 'parent_id' | 'ancestors'>): boolean {
  if (task.column === 'intake') return hasIntakeCard(task)
  if (task.parent_id == null || task.column === 'now') return true
  return task.column === 'later' && task.ancestors?.at(-1)?.column === 'done'
}

/** Whether a Card is a Child Task's outside Now: it stays where it is, as its place is its parent's. */
export function staysPut(task: Pick<CardTask, 'column' | 'parent_id'>): boolean {
  return task.parent_id != null && task.column !== 'now'
}

/**
 * The Labels in use on a Project's Tasks, Child Tasks included, each once however it is cased
 * (as first met), in alphabetical order.
 */
export function labelsInUse(
  tasks: readonly Pick<CardTask, 'project_id' | 'labels'>[],
  projectId: number,
): string[] {
  const seen = new Map<string, string>()
  for (const task of tasks) {
    if (task.project_id !== projectId) continue
    for (const label of task.labels) {
      const key = label.name.toLowerCase()
      if (!seen.has(key)) seen.set(key, label.name)
    }
  }
  return [...seen.values()].sort((a, b) => a.toLowerCase().localeCompare(b.toLowerCase()))
}

/** A Task matches when it has every chosen Label, whatever its case. Nothing chosen matches all. */
export function matchesLabels(task: Pick<CardTask, 'labels'>, chosen: readonly string[]): boolean {
  return chosen.every((name) => hasLabel(task.labels, name))
}

/** Chooses a Label, or takes it off when it is chosen already; Labels are told apart without case. */
export function toggleLabel(chosen: readonly string[], name: string): string[] {
  return hasLabel(chosen.map((n) => ({ name: n })), name)
    ? chosen.filter((n) => n.toLowerCase() !== name.toLowerCase())
    : [...chosen, name]
}

export type FilteredBoard<T extends Filterable> = {
  columns: Record<BoardColumnName, T[]>
  /** The Tasks shown without a Card of their own: a Child Task that is not in Now. */
  cardless: Set<number>
  /**
   * The Tasks each Column would show if all of them matched, Child Tasks included: what "2 of 9"
   * counts out of.
   */
  totals: Record<BoardColumnName, number>
}

/**
 * The board narrowed to the Tasks with every chosen Label, from the board read with its Child
 * Tasks. A Card stays where it is. A matching Child Task without a Card is shown in the Column of
 * its topmost Parent Task, right after it; one in Done stays in Done. An open Child Task is never
 * shown in Done or left out: when its topmost Parent Task is in Done, or was not read because it
 * is not among the last finished, it comes last in Later. A Parent Task that does not match is not
 * shown because a child does.
 */
export function filterBoard<T extends Filterable>(
  board: Record<BoardColumnName, T[]>,
  chosen: readonly string[],
): FilteredBoard<T> {
  const everything = COLUMN_NAMES.flatMap((name) => board[name])
  const byId = new Map(everything.map((task) => [task.id, task]))
  const cardless = new Set<number>()
  const totals = { now: 0, next: 0, later: 0, done: 0 }
  const placed: Record<BoardColumnName, { task: T; key: number }[]> = {
    now: [],
    next: [],
    later: [],
    done: [],
  }
  for (const name of COLUMN_NAMES) {
    board[name].forEach((task, index) => {
      let column = name
      let key = index
      if (!hasCard(task) && name !== 'done') {
        const top = byId.get(task.ancestor_ids[0])
        const open = top && top.column !== 'done' ? top : undefined
        column = (open?.column as BoardColumnName | undefined) ?? 'later'
        // Just after its topmost Parent Task, and after its siblings already placed there.
        const at = open ? board[column].indexOf(open) : board.later.length
        key = keyAfter(at, index)
      }
      totals[column] += 1
      if (!matchesLabels(task, chosen)) return
      if (!hasCard(task)) cardless.add(task.id)
      placed[column].push({ task, key })
    })
  }
  const columns = { now: [], next: [], later: [], done: [] } as Record<BoardColumnName, T[]>
  for (const name of COLUMN_NAMES) {
    columns[name] = placed[name].sort((a, b) => a.key - b.key).map((entry) => entry.task)
  }
  return { columns, cardless, totals }
}

/** A Column's count while filtered: `2 of 9`. */
export function filteredCount(shown: number, total: number): string {
  return `${shown} of ${total}`
}
