/**
 * The Comments of a Task in Intake (ADR-0082). Those of a Linked Task that can be taken on by
 * itself come with the text it is taken on by (`GET .../take-on`), from one reading of GitHub, so
 * that the timeline shows what a press approves. All others are read by themselves.
 */
import type { Comments } from './api'

/** A Task's Comments as the timeline shows them, however they are read. */
export type CommentsReading = {
  data: Comments | undefined
  error: Error | null
  isFetching: boolean
  refetch: () => unknown
}

/** Where the query of the take-on reading stands. */
type SheetQuery = {
  isFetching: boolean
  isPending: boolean
  isPlaceholderData: boolean
  error: Error | null
}

/**
 * Whether the Task's Comments come with the text it is taken on by: it is a Linked Task that can
 * be taken on by itself (`own`), and that reading is not refused for a closed Issue.
 */
export function commentsComeWithText(task: {
  own: boolean
  linked: boolean
  notOpen: boolean
}): boolean {
  return task.own && task.linked && !task.notOpen
}

/**
 * Whether the take-on reading is refused because the Issue is not open, as after it was closed on
 * GitHub and before a Sync. Its Comments can be read all the same, by themselves. Only an answer
 * changes this: `before` holds while a reading is on its way.
 */
export function issueNotOpen(before: boolean, sheet: SheetQuery): boolean {
  if (sheet.isFetching || sheet.isPending || sheet.isPlaceholderData) return before
  return (sheet.error as { reason?: string } | null)?.reason === 'issue_not_open'
}

/**
 * The take-on reading as the timeline shows its Comments. `read` is what it carries, and
 * `earlier` the last that was read, which stays where a later reading fails. A reading made
 * because the Task changed, with the one before still shown, is not said to be loading.
 */
export function commentsOfTakeOn(
  sheet: SheetQuery,
  read: Comments | null | undefined,
  earlier: Comments | undefined,
): Omit<CommentsReading, 'refetch'> {
  return {
    data: read ?? earlier,
    error: sheet.error,
    isFetching: sheet.isPending || (sheet.isFetching && !sheet.isPlaceholderData),
  }
}
