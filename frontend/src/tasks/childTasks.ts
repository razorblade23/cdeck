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
