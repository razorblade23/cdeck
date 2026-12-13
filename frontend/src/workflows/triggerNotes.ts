/** The notes a dropped label gain leaves on a Task's Card (ADR-0018), as pure functions. */

/** Group a Project's notes by Task, each Task's in the order given (oldest first). */
export function notesByTask<T extends { task_id: number }>(notes: readonly T[]): Map<number, T[]> {
  const grouped = new Map<number, T[]>()
  for (const note of notes) {
    const found = grouped.get(note.task_id)
    if (found) found.push(note)
    else grouped.set(note.task_id, [note])
  }
  return grouped
}
