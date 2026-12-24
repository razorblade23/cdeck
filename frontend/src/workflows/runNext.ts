import type { components } from '../api/schema'
import type { Task } from '../tasks/api'
import { matchedRuleText } from '../tasks/track.ts'
import { namedTask } from '../tasks/taskNumber.ts'

export type RunNextPlan = components['schemas']['RunNextPlanRead']
export type RunNextTask = components['schemas']['PlannedTaskRead']
export type RunNextLeftOut = components['schemas']['LeftOutRead']
export type RunNextBegun = components['schemas']['RunNextBegun']
export type RunNextFailure = components['schemas']['FailureRead']

type PickEntry = { task_id: number; workflow_id: string | null }

/**
 * What the **▷ Run Next** button says before the dialog is opened: how many of Next's Tasks it can
 * run, and, where none, why not. A Task with an unfinished Run, a Parent Task (Run children
 * carries out its Child Tasks), or whose `▷ Run` would begin nothing, doesn't count.
 *
 * This is a cheap pre-count from Card data, and may differ from the plan: the dialog reads the
 * plan itself and is what decides.
 */
export function nextButton(
  cards: Pick<Task, 'id' | 'has_unfinished_run' | 'child_progress'>[],
  picks: PickEntry[] | undefined,
): { count: number; reason: string | null } {
  const refused = new Set(picks?.filter((p) => p.workflow_id === null).map((p) => p.task_id))
  const count = cards.filter(
    (c) => !c.has_unfinished_run && !c.child_progress && !refused.has(c.id),
  ).length
  if (count > 0) return { count, reason: null }
  if (cards.length === 0) return { count, reason: 'Next has no Tasks.' }
  return { count, reason: 'No Task in Next can be run now: see each Card for why.' }
}

/** The label of the button at the head of the Column. */
export function nextButtonLabel(count: number): string {
  return count > 0 ? `▷ Run Next (${count})` : '▷ Run Next'
}

/** The Task ids to send: the listed Tasks that are not unticked, in the plan's order. */
export function tickedIds(
  plan: Pick<RunNextPlan, 'tasks'> | undefined,
  unticked: ReadonlySet<number>,
) {
  return (plan?.tasks ?? []).map((t) => t.task_id).filter((id) => !unticked.has(id))
}

/** The confirming button: **Run n Tasks**. */
export function runLabel(count: number): string {
  return `Run ${count} ${count === 1 ? 'Task' : 'Tasks'}`
}

/** A row's Workflow in words, with the Track rule that chose it where there is one. */
export function workflowLine(
  task: Pick<RunNextTask, 'workflow_name' | 'rule_name' | 'rule_place'>,
) {
  const rule = matchedRuleText(task.rule_name, task.rule_place)
  const how = rule === null ? 'not triaged yet' : rule
  return `${task.workflow_name} (${how})`
}

/** What a row says besides its Workflow: that its Run waits for what blocks it. */
export function waitLine(task: Pick<RunNextTask, 'waits'>): string | null {
  return task.waits ? 'Will wait for its blockers' : null
}

/** One Task left out, with its reason. */
export function leftOutLine(item: Pick<RunNextLeftOut, 'task_number' | 'title' | 'message'>) {
  return `${namedTask(item.task_number, item.title)}: ${item.message}`
}

/** Whether the request was refused because what was shown has changed since. */
export function planChanged(error: unknown): boolean {
  return (error as { reason?: string } | null)?.reason === 'plan_changed'
}

/** What to say after a Dispatch failed part-way: the Runs begun, and the Task that failed. */
export function failureLine(begun: Pick<RunNextBegun, 'runs' | 'failed'>): string | null {
  const { failed, runs } = begun
  if (failed === null) return null
  const began = runs.length === 0 ? 'None began' : `${runs.length} began`
  const task = namedTask(failed.task_number, failed.title)
  return `${began}. ${task} could not begin: ${failed.message} The Tasks after it were not begun.`
}

/** The sentence over the lists. */
export function planSummary(plan: Pick<RunNextPlan, 'tasks' | 'left_out'>): string {
  const count = plan.tasks.length
  const out = plan.left_out.length
  const tasks = `${count} ${count === 1 ? 'Task' : 'Tasks'}`
  const start =
    `${tasks} in Next, in the order of its Cards. Each begins as its own ▷ Run would, ` +
    'and your confirmation is the Approval of each.'
  return out === 0 ? start : `${start} ${out} left out.`
}

/** Said under the list: the Runs go on alone until one needs you. */
export const GATES_WAIT = 'Gates and questions wait for you. Nothing answers for you.'
