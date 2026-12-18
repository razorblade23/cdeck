// The `.ts` extension lets node's test runner load this file.
import type { ApprovedTaskText, ParentRetry } from './api'

/** Whether the Run is a Parent cancelled At its Join, so that its Retry may bring Child Runs back. */
export function atCancelledJoin(run: {
  state: string
  parent: unknown | null
  steps: { state: string; type: string }[]
}): boolean {
  if (run.state !== 'cancelled' || run.parent !== null) return false
  return run.steps.some((s) => s.state === 'cancelled' && s.type === 'join')
}

export type ParentRetryView = {
  /** Each returning Child Run, with the text its Retry approves. */
  returning: { taskId: number; title: string; text: ApprovedTaskText }[]
  /** Each Child Run that stays Cancelled, with why. */
  excluded: { taskId: number; title: string; reason: string }[]
  /** Set where Child Runs were cancelled with the Parent and none comes back. */
  warning: string | null
}

const NONE_RETURNS =
  'No Child Run comes back: the Join will go on without them. You can still Retry.'

/** What the Retry form lists, or null where no Parent Retry is offered. */
export function parentRetryView(data: ParentRetry | undefined): ParentRetryView | null {
  if (!data?.offered) return null
  return {
    returning: data.returning.map((c) => ({ taskId: c.task_id, title: c.title, text: c.text })),
    excluded: data.excluded.map((c) => ({
      taskId: c.task_id,
      title: c.title,
      reason: c.reason.message,
    })),
    warning: data.returning.length === 0 ? NONE_RETURNS : null,
  }
}

/** The `children` a press sends: each returning child's Task id and the text shown for it. */
export function childrenToSend(view: ParentRetryView): { [taskId: string]: ApprovedTaskText } {
  return Object.fromEntries(view.returning.map((c) => [String(c.taskId), c.text]))
}

/** Whether a refusal says the set or the texts changed since the form was read. */
export function isIssueChanged(error: Error | null | undefined): boolean {
  return (error as { reason?: string } | null | undefined)?.reason === 'issue_changed'
}
