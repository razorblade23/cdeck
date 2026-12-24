/**
 * A Task's number, written `T-42`: what names it within its Project. Never give it the Task's id,
 * which is cdeck's own key (docs/board.md).
 */
export const taskNumber = (number: number) => `T-${number}`

/**
 * `T-42 Fix login`: a Task by its number and title, with whichever of the two is known. A Task that
 * is gone has no number any more.
 */
export function namedTask(number: number | null | undefined, title?: string | null): string {
  return (
    [number != null && taskNumber(number), title].filter(Boolean).join(' ') || 'a deleted Task'
  )
}
