import type { Task } from './api'
import { noDrag } from './cardDrag'
import { issueStillOpen } from './parentCard'

/**
 * A line on the Card and in the panel of a Linked Task you finished in cdeck, saying that its
 * Issue is still open on GitHub, with a link to it. Nothing for any other Task.
 */
export function IssueStillOpen({ task }: { task: Task }) {
  const issue = issueStillOpen(task)
  if (!issue) return null
  return (
    <small className="card-parent-note" data-kind="issue_open">
      Its Issue{' '}
      <a href={issue.url} target="_blank" rel="noreferrer" {...noDrag}>
        #{issue.number}
      </a>{' '}
      is still open on GitHub.
    </small>
  )
}
