import type { components } from '../api/schema'
import type { Task } from '../tasks/api'
import { isOpenChild } from '../tasks/childTasks.ts'
import { namedTask, taskNumber } from '../tasks/taskNumber.ts'

export type RunChildrenPlan = components['schemas']['RunChildrenPlanRead']
export type PlannedChild = components['schemas']['PlannedChildRead']
export type LeftOutChild = components['schemas']['LeftOutRead']

/**
 * Whether a Task offers **Run children**: it is not in Done, has no unfinished Run, and has a Child
 * Task that is not in Done or Intake. Whether any of them can be carried out is what the dialog tells.
 */
export function canRunChildren(task: Pick<Task, 'column' | 'has_unfinished_run' | 'children'>) {
  return (
    task.column !== 'done' &&
    !task.has_unfinished_run &&
    task.children.some(isOpenChild)
  )
}


/** The Workflow the dialog starts on: the one picked if it is still offered, else the first. */
export function chosenWorkflow(plan: Pick<RunChildrenPlan, 'workflows'>, picked: string | null) {
  if (picked !== null && plan.workflows.some((w) => w.id === picked)) return picked
  return plan.workflows[0]?.id ?? null
}

/** What a Child Task to be carried out builds on, in words; null where it builds on nothing. */
export function buildsOn(child: Pick<PlannedChild, 'blocked_by_numbers'>): string | null {
  if (child.blocked_by_numbers.length === 0) return null
  return `Builds on ${child.blocked_by_numbers.map(taskNumber).join(', ')}`
}

/** One Child Task left out, with its reason. */
export function leftOutLine(item: Pick<LeftOutChild, 'task_number' | 'title' | 'message'>) {
  return `${namedTask(item.task_number, item.title)}: ${item.message}`
}

/** The sentence over the lists: what will be carried out, and in what order. */
export function planSummary(plan: Pick<RunChildrenPlan, 'children' | 'left_out'>): string {
  const count = plan.children.length
  const out = plan.left_out.length
  const start = `${count} Child Task${count === 1 ? '' : 's'} will be carried out, one after another where one builds on another`
  return out === 0 ? `${start}.` : `${start}. ${out} left out.`
}

/** Whether the request was refused because what was shown has changed since. */
export function planChanged(error: unknown): boolean {
  return (error as { reason?: string } | null)?.reason === 'plan_changed'
}

/** The button of the dialog: begun, or why not. */
export function canBegin(plan: RunChildrenPlan | undefined, workflow: string | null) {
  return plan !== undefined && plan.refusal === null && workflow !== null
}

/**
 * The choice **Merge when all children are done**: whether it can be ticked, why not, and what is
 * sent. It is unticked each time the dialog opens, and only what is both ticked and still possible
 * in the plan on screen is sent.
 */
export function mergeChoice(
  plan: Pick<RunChildrenPlan, 'merge_unavailable'> | undefined,
  ticked: boolean,
) {
  const reason = plan?.merge_unavailable?.message ?? null
  const available = plan !== undefined && reason === null
  return { available, reason, checked: available && ticked }
}

/**
 * Where the combined work goes, as the dialog says it: `merging` is whether **Merge when all
 * children are done** is ticked and possible. A Project with no GitHub repo has no Pull requests.
 */
export function combinedSentence(
  plan: Pick<RunChildrenPlan, 'merge_unavailable'>,
  merging: boolean,
): string {
  const combined = 'The work is combined on the Parent Task’s branch'
  if (merging) return `${combined} and merged into the default branch when all children are done.`
  if (plan.merge_unavailable?.reason === 'no_repo')
    return `${combined}, for you to review. You can then Merge it yourself.`
  return `${combined}, for you to review as one Pull request.`
}

/** Whether the request was refused because Merge can no longer be chosen. */
export function mergeRefused(error: unknown): boolean {
  return (error as { reason?: string } | null)?.reason === 'merge_unavailable'
}

/** The checkbox of the dialog: it turns on Resolution for the Combine step and for the Delegate step's Child Runs. */
export const RESOLVE_LABEL = 'Let an Agent resolve conflicts'

export const RESOLVE_HELP =
  'If combining the children’s branches meets a Conflict, or a Child Run meets one merging its blockers, an Agent edits the files. ' +
  'After the Combine step a Gate follows, where you keep or refuse what it made; a Child Run’s Resolution has no Gate. ' +
  'The Agent has no network and may be unable to run tests. Left unticked, a Conflict fails the Run.'
