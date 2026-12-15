import type { Task } from './api'
import { taskNumber } from './taskNumber.ts'

type Blocker = Task['blocked_by'][number]

/** The blockers of a Task that are not yet in Done: what keeps it Blocked. */
export function openBlockers(task: Pick<Task, 'blocked_by'>): Blocker[] {
  return task.blocked_by.filter((blocker) => blocker.column !== 'done')
}

/** `T-3 Set up, T-4 Schema`: the open blockers, named as a Start's warning names them. */
export function blockerNames(blockers: readonly Pick<Blocker, 'id' | 'title'>[]): string {
  return blockers.map((b) => `${taskNumber(b.id)} ${b.title}`).join(', ')
}

/**
 * The Tasks a Task may be blocked by: any other of its Project that is not above or below it in
 * the tree and not one it already waits on or that it blocks. The server still has the last word,
 * as it also refuses a longer loop.
 */
export function blockerChoices(
  task: Pick<Task, 'id' | 'project_id' | 'ancestor_ids' | 'blocked_by' | 'blocks'>,
  board: readonly Pick<Task, 'id' | 'project_id' | 'ancestor_ids'>[],
): number[] {
  const taken = new Set([...task.blocked_by, ...task.blocks].map((b) => b.id))
  return board
    .filter(
      (other) =>
        other.id !== task.id &&
        other.project_id === task.project_id &&
        !taken.has(other.id) &&
        !task.ancestor_ids.includes(other.id) &&
        !other.ancestor_ids.includes(task.id),
    )
    .map((other) => other.id)
}

/** A parent's Child Tasks with the unblocked ones first, each group in the order given. */
export function unblockedFirst<T extends { id: number }>(
  children: readonly T[],
  blockedIds: readonly number[],
): T[] {
  const blocked = new Set(blockedIds)
  return [...children.filter((c) => !blocked.has(c.id)), ...children.filter((c) => blocked.has(c.id))]
}

/** What a Card or the panel says of a Task's blockers, or null when there is nothing to say. */
export function blockedLine(
  task: Pick<Task, 'blocked' | 'blocked_by' | 'freed_by_wontfix'>,
): string | null {
  if (task.blocked) return `Blocked by ${blockerNames(openBlockers(task))}`
  if (task.freed_by_wontfix.length > 0) {
    const dropped = task.blocked_by.filter((b) => task.freed_by_wontfix.includes(b.id))
    return `Free: ${blockerNames(dropped)} was dropped as wontfix, not done`
  }
  return null
}
