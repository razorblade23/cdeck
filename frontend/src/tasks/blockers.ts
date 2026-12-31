import type { Task } from './api'
import { taskNumber } from './taskNumber.ts'

type Blocker = Task['blocked_by'][number]
type Named = Pick<Blocker, 'number'> & Partial<Pick<Blocker, 'in_intake'>>

/** `T-3`, saying so of one in Intake, which is nowhere on the Board to be found. */
function numberInPlace(blocker: Named): string {
  return `${taskNumber(blocker.number)}${blocker.in_intake ? ' (in Intake)' : ''}`
}

/** The blockers of a Task that are not yet in Done: what keeps it Blocked. */
export function openBlockers(task: Pick<Task, 'blocked_by'>): Blocker[] {
  return task.blocked_by.filter((blocker) => blocker.column !== 'done')
}

/** `T-3 Set up, T-4 Schema`: the open blockers, named as a Start's warning names them. */
export function blockerNames(blockers: readonly (Named & Pick<Blocker, 'title'>)[]): string {
  return blockers.map((b) => `${numberInPlace(b)} ${b.title}`).join(', ')
}

/** `Blocked by T-3, T-4`: what a Card says of a Blocked Task's open blockers, by number alone. */
export function blockedByNumbers(task: Pick<Task, 'blocked_by'>): string {
  return `Blocked by ${openBlockers(task).map(numberInPlace).join(', ')}`
}

/** A parent's Child Tasks with the unblocked ones first, each group in the order given. */
export function unblockedFirst<T extends { id: number }>(
  children: readonly T[],
  blockedIds: readonly number[],
): T[] {
  const blocked = new Set(blockedIds)
  return [...children.filter((c) => !blocked.has(c.id)), ...children.filter((c) => blocked.has(c.id))]
}

/**
 * What a Task's state marker says of its blockers, by number and title, or null when there is nothing
 * to say.
 */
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
