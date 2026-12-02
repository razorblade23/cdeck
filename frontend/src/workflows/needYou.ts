import { runStateLabel } from './runView.ts'

/** A Run that needs you, as the server lists it: it alone decides which Runs those are. */
type NeedingSource = {
  run_id: number
  task_title: string
  workflow_name: string
  state: string
}

/**
 * The header's `◆ n`, or `null` while no Run needs you (or the list is not read yet), when there is
 * no button at all.
 */
export function needYouButton(runs: NeedingSource[] | undefined) {
  if (!runs || runs.length === 0) return null
  const n = runs.length
  return { text: `◆ ${n}`, label: `${n} ${n === 1 ? 'Run needs' : 'Runs need'} you` }
}

/** The rows of the list the button opens: each a Task, its Workflow and the Run's state. */
export function needYouRows(runs: NeedingSource[]) {
  return runs.map((run) => ({
    runId: run.run_id,
    taskTitle: run.task_title,
    workflowName: run.workflow_name,
    stateLabel: runStateLabel(run.state),
  }))
}

/**
 * The badge on the Workflows header entry: the count of Runs At a Gate among those needing you, or
 * `null` at zero (or before the list is read), when there is no badge.
 */
export function gateBadge(runs: NeedingSource[] | undefined) {
  const n = runs?.filter((run) => run.state === 'at_gate').length ?? 0
  if (n === 0) return null
  return { text: String(n), label: `${n} ${n === 1 ? 'Run' : 'Runs'} At a Gate` }
}
