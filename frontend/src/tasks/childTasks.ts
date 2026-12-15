import type { Task } from './api'
import { taskNumber } from './taskNumber.ts'

/** The path above a Task, such as `T-40 › T-41`, top first; empty for a Task with no parent. */
export function pathNumbers(task: Pick<Task, 'ancestor_ids'>): string[] {
  return task.ancestor_ids.map(taskNumber)
}

/** How far a Parent Task is: `3/8` of its Child Tasks are in Done; null without any. */
export function progressText(task: Pick<Task, 'child_progress'>): string | null {
  const progress = task.child_progress
  return progress ? `${progress.done}/${progress.total}` : null
}

/**
 * The Tasks a Task may be moved under: any other on the board that is not below it, as the server
 * would refuse a loop. The server still has the last word, as the board may lack Tasks.
 */
export function parentChoices(
  task: Pick<Task, 'id' | 'project_id'>,
  board: readonly Pick<Task, 'id' | 'project_id' | 'ancestor_ids'>[],
): number[] {
  return board
    .filter(
      (other) =>
        other.id !== task.id &&
        other.project_id === task.project_id &&
        !other.ancestor_ids.includes(task.id),
    )
    .map((other) => other.id)
}
