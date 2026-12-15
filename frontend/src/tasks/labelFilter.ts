import type { CardTask, ColumnName } from './api'
import { hasLabel } from './labels.ts'

const COLUMN_NAMES: ColumnName[] = ['now', 'next', 'later', 'done']

type Filterable = Pick<CardTask, 'id' | 'column' | 'parent_id' | 'ancestor_ids' | 'labels'> & {
  project_id: number
}

/** Whether a Task has a Card of its own: a Child Task has one only in Now. */
export function hasCard(task: Pick<CardTask, 'column' | 'parent_id'>): boolean {
  return task.parent_id == null || task.column === 'now'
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
  columns: Record<ColumnName, T[]>
  /** The Tasks shown without a Card of their own: a Child Task that is not in Now. */
  cardless: Set<number>
  /** The Cards each Column holds, shown or not: what "2 of 9" counts out of. */
  totals: Record<ColumnName, number>
}

/**
 * The board narrowed to the Tasks with every chosen Label, from the board read with its Child
 * Tasks. A Card stays where it is. A matching Child Task without a Card is shown in the Column of
 * its topmost Parent Task, right after it; one in Done stays in Done. Done holds only what the
 * board read, so a Child Task whose topmost Parent Task was not read is left out. A Parent Task
 * that does not match is not shown because a child does.
 */
export function filterBoard<T extends Filterable>(
  board: Record<ColumnName, T[]>,
  chosen: readonly string[],
): FilteredBoard<T> {
  const everything = COLUMN_NAMES.flatMap((name) => board[name])
  const byId = new Map(everything.map((task) => [task.id, task]))
  const cardless = new Set<number>()
  const totals = { now: 0, next: 0, later: 0, done: 0 }
  const placed: Record<ColumnName, { task: T; key: number }[]> = {
    now: [],
    next: [],
    later: [],
    done: [],
  }
  for (const name of COLUMN_NAMES) {
    board[name].forEach((task, index) => {
      if (hasCard(task)) {
        totals[name] += 1
        if (matchesLabels(task, chosen)) placed[name].push({ task, key: index })
        return
      }
      if (!matchesLabels(task, chosen)) return
      if (name === 'done') {
        cardless.add(task.id)
        placed.done.push({ task, key: index })
        return
      }
      const top = byId.get(task.ancestor_ids[0])
      if (!top) return
      const at = board[top.column].indexOf(top)
      cardless.add(task.id)
      // Just after its topmost Parent Task, and after its siblings already placed there.
      placed[top.column].push({ task, key: at + 0.5 + index / 1e6 })
    })
  }
  const columns = { now: [], next: [], later: [], done: [] } as Record<ColumnName, T[]>
  for (const name of COLUMN_NAMES) {
    columns[name] = placed[name].sort((a, b) => a.key - b.key).map((entry) => entry.task)
  }
  return { columns, cardless, totals }
}

/** A Column's count while filtered: `2 of 9`. */
export function filteredCount(shown: number, total: number): string {
  return `${shown} of ${total}`
}
