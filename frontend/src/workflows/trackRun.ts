import type { Task } from '../tasks/api'
import { offersWorkflow } from './workflowButton.ts'

/** What `▷ Run` does for a Task, as the server resolved it: the Workflow, or why none. */
export type TrackRunEntry = {
  task_id: number
  workflow_id: string | null
  workflow_name: string | null
  blocked_reason: string | null
}

export type TrackRunButton = {
  offered: boolean
  workflowId: string | null
  blockedReason: string | null
}

/**
 * Whether the Card offers `▷ Run` and what it begins. It is offered where `▷ Workflow` was, and
 * disabled with the reason where the Track is `human` or its pick is blocked. Until the server's
 * resolution is read it can't run.
 */
export function trackRunButton(
  task: Pick<Task, 'column' | 'has_unfinished_run'>,
  entry: TrackRunEntry | undefined,
): TrackRunButton {
  return {
    offered: offersWorkflow(task),
    workflowId: entry?.workflow_id ?? null,
    blockedReason: entry?.blocked_reason ?? null,
  }
}

type TaskTrack = Pick<Task, 'track' | 'track_source' | 'track_reason'>

/** What the Dispatch sheet says before you confirm a `▷ Run`: the Track and its source. */
export function runSheetWhy(task: TaskTrack): string {
  if (task.track === null) return 'untriaged, so Triage runs first'
  const by = task.track_source === 'user' ? 'you' : 'triage'
  const base = `${task.track}, set by ${by}`
  return task.track_reason ? `${base}: ${task.track_reason}` : base
}

type RunTrack = {
  track: string | null
  track_source: string | null
  track_reason: string | null
}

/**
 * The Run drawer header's "Track · why": the triage reason, the override, or untriaged. The reason
 * is text from an Agent's output or the user, shown as such.
 */
export function runHeaderTrack(run: RunTrack): string {
  if (run.track === null) return 'untriaged'
  if (run.track_source === null) return run.track
  const why = run.track_reason ? `${run.track_source}: ${run.track_reason}` : run.track_source
  return `${run.track} · ${why}`
}

type PickerWorkflow = { id: string; name: string; projects: string[] | null; usable: boolean }

/**
 * The Workflows a Project's picker lists: valid files that name the Project. A saved pick that no
 * longer qualifies stays in the list, so that the picker shows what is saved.
 */
export function pickerChoices(
  all: PickerWorkflow[],
  projectName: string,
  current: string | null,
): { id: string; name: string }[] {
  const choices = all.filter((w) => w.usable && w.projects?.includes(projectName))
  if (current !== null && !choices.some((w) => w.id === current)) {
    return [...choices.map(({ id, name }) => ({ id, name })), { id: current, name: current }]
  }
  return choices.map(({ id, name }) => ({ id, name }))
}
