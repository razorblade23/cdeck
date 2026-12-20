import type { Task } from '../tasks/api'
import { offersWorkflow } from './workflowButton.ts'
import { runStateLabel, type RunState } from './runStates.ts'
import type { TrackPickRead } from './api'

export type TrackRunButton = {
  offered: boolean
  workflowId: string | null
  refusalReason: string | null
}

/**
 * Whether the Card offers `▷ Run` and what it begins. It is offered where `▷ Workflow` was, and
 * disabled with the reason where the Track is `human` or its pick is refused. Until the server's
 * resolution is read it can't run.
 */
export function trackRunButton(
  task: Pick<Task, 'column' | 'has_unfinished_run'>,
  entry: TrackPickRead | undefined,
): TrackRunButton {
  return {
    offered: offersWorkflow(task),
    workflowId: entry?.workflow_id ?? null,
    refusalReason: entry?.refusal_reason ?? null,
  }
}

type TaskTrack = Pick<Task, 'track' | 'assessment_source' | 'assessment_reason'>

/** What the Dispatch sheet says before you confirm a `▷ Run`: the Track and its source. */
export function runSheetWhy(task: TaskTrack): string {
  if (task.track === null) return 'untriaged, so Triage runs first'
  const by = task.assessment_source === 'you' ? 'you' : task.assessment_source
  const base = `${task.track}, set by ${by}`
  return task.assessment_reason ? `${base}: ${task.assessment_reason}` : base
}

type RunTrack = {
  track: string | null
  assessment_source: string | null
  assessment_reason: string | null
}

/**
 * The Run page header's Track and why, which it shows on lines of their own: the triage reason,
 * the override, or untriaged. The reason is text from an Agent's output or the user, shown as such.
 */
export function runTrackParts(run: RunTrack): { track: string; why: string | null } {
  if (run.track === null) return { track: 'untriaged', why: null }
  if (run.assessment_source === null) return { track: run.track, why: null }
  const why = run.assessment_reason ? `${run.assessment_source}: ${run.assessment_reason}` : run.assessment_source
  return { track: run.track, why }
}

type HandoverLink = { run_id: number; workflow_name: string; state: RunState }

type RunHandover = {
  track: string | null
  track_to: string | null
  track_to_reason: string | null
  track_note: string | null
  follow_on: HandoverLink | null
  carried_from: HandoverLink | null
  /** Set where a Gate's Answer, not a carried-over Approval, began the Run. */
  approval?: { answer: string | null } | null
}

/**
 * What the Run page says of a Track change: "from to" with the reason where the Run ended at a
 * Step that named a Track, a note where it changed nothing, and the links between the ending Run
 * and the follow-on Run. The reason is text from an Agent, shown as such.
 */
export function trackHandover(run: RunHandover) {
  const change =
    run.track_to === null
      ? null
      : `${run.track ?? 'untriaged'} → ${run.track_to}${run.track_to_reason ? `: ${run.track_to_reason}` : ''}`
  return {
    change,
    note: run.track_note,
    followOn: run.follow_on
      ? {
          runId: run.follow_on.run_id,
          text: `Followed by ${run.follow_on.workflow_name} · ${runStateLabel(run.follow_on.state)}`,
        }
      : null,
    carriedFrom: run.carried_from
      ? {
          runId: run.carried_from.run_id,
          text: run.approval
            ? `Approved by your ${run.approval.answer} at the Gate of ${run.carried_from.workflow_name}`
            : `Approval carried over from ${run.carried_from.workflow_name}`,
        }
      : null,
  }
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
