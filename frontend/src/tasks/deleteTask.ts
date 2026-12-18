/**
 * What the user has confirmed of a deletion of a Task. `children` says what becomes of its Child
 * Tasks: kept, which is the default, or deleted with it. `runsAnswered`: the Queued Runs you agreed
 * to start, after a refusal for Queued Runs (see `askingAboutRuns`).
 */
export type DeleteConfirmations = {
  stopSession: boolean
  discardUnfinished: boolean
  children?: 'keep' | 'delete'
  runsAnswered?: number[]
}

/** Where the DELETE for a Task goes, with what was confirmed; each Run answered given once. */
export function deleteTaskPath(
  taskId: number,
  { stopSession, discardUnfinished, children, runsAnswered }: DeleteConfirmations,
): string {
  const query = new URLSearchParams()
  if (stopSession) query.set('stop_session', 'true')
  if (discardUnfinished) query.set('discard_unfinished', 'true')
  if (children === 'delete') query.set('children', 'delete')
  for (const id of runsAnswered ?? []) query.append('runs_answered', String(id))
  return `/tasks/${taskId}${query.size > 0 ? `?${query}` : ''}`
}
