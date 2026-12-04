import type { Task } from '../tasks/api'

/**
 * Whether a Task's Card offers `▷ Workflow`: not while the Task is in Done, and not while it has
 * an unfinished Run (Queued, Running, At a Gate or Asking), as a Task has at most one.
 */
export function offersWorkflow(task: Pick<Task, 'column' | 'has_unfinished_run'>): boolean {
  return task.column !== 'done' && !task.has_unfinished_run
}
