import type { Task } from './api'
import { childrenSummary, runTone, type ChildStateCount } from '../desk/deskView.ts'
import { runListLabel } from '../workflows/runStates.ts'

/**
 * Whether a Child Task is an open one of a Parent Task that is on the board: not in Done, nor in
 * Intake, where it doesn't count until you take it on. The panel still lists it.
 */
export function isOpenChild(child: Pick<Task['children'][number], 'column'>): boolean {
  return child.column !== 'done' && child.column !== 'intake'
}

/**
 * What a Parent Task's Card and its Child Tasks heading say: `3/8 done`, with `· 2 completed` for the
 * open Child Tasks whose latest Run Completed, which are not done until merged. Where none of them
 * counts as all wait in Intake, `2 in Intake`.
 */
export function progressWords(task: Pick<Task, 'child_progress' | 'children'>): string {
  const progress = progressText(task)
  if (progress === null) return `${task.children.length} in Intake`
  const completed = task.children.filter(
    (child) => isOpenChild(child) && child.latest_run_state === 'completed',
  ).length
  return completed > 0 ? `${progress} done · ${completed} completed` : `${progress} done`
}

/**
 * What both say in place of that while the Parent Task has an unfinished Run: how many of its open
 * Child Tasks have their latest Run in each state, as the Desk counts Child Runs. Null without such
 * a Run, or while none of them has a Run.
 */
export function childRunCounts(
  task: Pick<Task, 'has_unfinished_run' | 'children'>,
): ChildStateCount[] | null {
  if (!task.has_unfinished_run) return null
  const runs = task.children.filter(isOpenChild).flatMap(({ latest_run_state: state }) =>
    state ? [{ stateLabel: runListLabel(state), tone: runTone(state) }] : [],
  )
  return runs.length > 0 ? childrenSummary(runs).states : null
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
