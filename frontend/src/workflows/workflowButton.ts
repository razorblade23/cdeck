import type { Task } from '../tasks/api'

/**
 * Whether a Task's Card offers `▷ Workflow`: not while the Task is in Done, and not while it has
 * an unfinished Run (Queued, Running, At a Gate or Asking), as a Task has at most one.
 */
export function offersWorkflow(task: Pick<Task, 'column' | 'has_unfinished_run'>): boolean {
  return task.column !== 'done' && !task.has_unfinished_run
}

/**
 * Whether a Task's Card has its Run line in the controls row, in the place of Start or Resume, and
 * not under the title: while the Run is unfinished (Queued, Running, At a Gate, At a Join or
 * Asking). A live Session wins, and keeps its controls; one not known of (`null`) counts as none.
 * A Task in Done offers neither, so its line stays under the title.
 */
export function runLineTakesOffer(
  task: Pick<Task, 'column' | 'has_unfinished_run' | 'has_session'>,
): boolean {
  return task.column !== 'done' && task.has_unfinished_run && !task.has_session
}
