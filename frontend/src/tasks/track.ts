import type { Task } from './api'

export type Track = NonNullable<Task['track']>

/** What a Card shows for a Task's Track: its name, or `untriaged` without one. */
export function trackLabel(task: Pick<Task, 'track'>): string {
  return task.track ?? 'untriaged'
}

/** The Task's Assessment in a line: Kind · Effort · Areas, or null while it is untriaged. */
export function assessmentText(task: Pick<Task, 'kind' | 'effort' | 'areas'>): string | null {
  if (task.kind === null || task.effort === null) return null
  return [task.kind, task.effort, ...(task.areas.length > 0 ? [task.areas.join(', ')] : [])].join(
    ' · ',
  )
}

/** Where the Assessment came from, with the reason; null for a Task without one. */
export function trackSourceText(
  task: Pick<
    Task,
    | 'track'
    | 'assessment_source'
    | 'assessment_reason'
    | 'assessment_run_id'
    | 'track_awaits_dispatch'
  >,
): string | null {
  if (task.track == null || task.assessment_source == null) return null
  const who =
    task.assessment_source === 'you'
      ? 'you'
      : `${task.assessment_source} in Run #${task.assessment_run_id}`
  const set = task.assessment_reason ? `Set by ${who}: ${task.assessment_reason}` : `Set by ${who}`
  // A local Backend's Assessment starts no Run (ADR-0028): the Card says it is waiting on you.
  return task.track_awaits_dispatch
    ? `${set}. Chosen by a local Backend, so it is waiting for your Dispatch (▷ Run)`
    : set
}

/** Whether the Assessment can be changed: not while the Task has an unfinished Run. */
export function offersTrackOverride(task: Pick<Task, 'has_unfinished_run'>): boolean {
  return !task.has_unfinished_run
}
