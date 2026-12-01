import type { Task } from '../tasks/api'

/**
 * Whether a Task's Card offers `▷ Workflow`: not while the Task is in Done. It will also be
 * hidden while the Task has an unfinished Run, once Runs exist to be known.
 */
export function offersWorkflow(task: Pick<Task, 'column'>): boolean {
  return task.column !== 'done'
}
