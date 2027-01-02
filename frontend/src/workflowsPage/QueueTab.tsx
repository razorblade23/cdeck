import { openRun } from '../navigation'
import { useProjectRuns } from '../workflows/api'
import { queueRows } from '../workflows/projectRuns'
import { useNow } from '../useNow'

/**
 * The Project's Queue: its Queued Runs in the order they will run, which the server gives. A Run
 * held by the Plan limits says when they reset, as its Run page does. Each is a card that opens its Run page.
 */
export function QueueTab({ projectId }: { projectId: number }) {
  const runs = useProjectRuns(projectId)
  const now = useNow()
  if (runs.isPending) return <p className="workflows-status">Reading…</p>
  if (runs.error) {
    return (
      <p className="workflows-status" role="alert">
        {runs.error.message}
      </p>
    )
  }
  const rows = queueRows(runs.data, now)
  if (rows.length === 0) return <p className="workflows-status">The Queue is empty.</p>

  return (
    <ol className="run-list" aria-label="Queue">
      {rows.map((row) => (
        <li key={row.runId}>
          <button className="run-card" data-state="queued" onClick={() => openRun(row.runId)}>
            <span className="run-card-title">
              <span className="run-card-position">{row.position}.</span> {row.taskTitle}
            </span>
            <small className="run-card-meta">{row.workflowName}</small>
            {row.priority && <small className="run-card-meta">{row.priority}</small>}
            <small className="run-card-meta">{row.reason ?? 'Waiting its turn'}</small>
            <small className="run-card-meta">Waiting {row.waited}</small>
          </button>
        </li>
      ))}
    </ol>
  )
}
