import type { Task } from './api'

/**
 * Whether a Child Task is an open one of a Parent Task that is on the board: not in Done, nor in
 * Intake, where it doesn't count until you take it on. The panel still lists it.
 */
export function isOpenChild(child: Pick<Task['children'][number], 'column'>): boolean {
  return child.column !== 'done' && child.column !== 'intake'
}

/**
 * What the Child Tasks heading says: `3/8 done`, or, where none of them counts as all wait in
 * Intake, `2 in Intake`.
 */
export function progressWords(task: Pick<Task, 'child_progress' | 'children'>): string {
  const progress = progressText(task)
  return progress === null ? `${task.children.length} in Intake` : `${progress} done`
}

/** How far a Parent Task is: `3/8` of its Child Tasks are in Done; null without any. */
export function progressText(task: Pick<Task, 'child_progress'>): string | null {
  const progress = task.child_progress
  return progress ? `${progress.done}/${progress.total}` : null
}

/** How much of a Parent Task is done, from 0 to 1, for a bar; 0 without any Child Tasks. */
export function progressShare(task: Pick<Task, 'child_progress'>): number {
  const progress = task.child_progress
  return progress && progress.total > 0 ? progress.done / progress.total : 0
}
