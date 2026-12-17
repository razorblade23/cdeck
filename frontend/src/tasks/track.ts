import type { Task } from './api'

export type Track = NonNullable<Task['track']>

/**
 * The Tracks you may set, as the server lists them: the size order, then those apart from it,
 * `human` last. Until they are read, only the Task's own. One no longer listed stays shown.
 */
export function trackChoices(listed: { name: string }[] | undefined, current: string | null) {
  const names = listed?.map((t) => t.name) ?? []
  return current !== null && !names.includes(current) ? [current, ...names] : names
}

/** What a Card shows for a Task's Track: its name, or `untriaged` without one. */
export function trackLabel(task: Pick<Task, 'track'>): string {
  return task.track ?? 'untriaged'
}

/** Where the Track came from, with the reason; null for a Task without a Track. */
export function trackSourceText(
  task: Pick<
    Task,
    'track' | 'track_source' | 'track_reason' | 'track_run_id' | 'track_awaits_dispatch'
  >,
): string | null {
  if (task.track === null || task.track_source === null) return null
  const who =
    task.track_source === 'override' ? 'you' : `${task.track_source} in Run #${task.track_run_id}`
  const set = task.track_reason ? `Set by ${who}: ${task.track_reason}` : `Set by ${who}`
  // A local Backend's Track starts no Run (ADR-0028): the Card says it is waiting on you.
  return task.track_awaits_dispatch
    ? `${set}. Chosen by a local Backend, so it is waiting for your Dispatch (▷ Run)`
    : set
}

/** Whether the Track can be overridden: not while the Task has an unfinished Run. */
export function offersTrackOverride(task: Pick<Task, 'has_unfinished_run'>): boolean {
  return !task.has_unfinished_run
}
