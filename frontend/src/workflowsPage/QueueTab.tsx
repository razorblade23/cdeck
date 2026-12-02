import { openRunDrawer } from '../workflows/overlays'
import { useProjectRuns } from '../workflows/api'
import { queueRows } from '../workflows/projectRuns'
import { useNow } from '../useNow'

/**
 * The Project's Queue: its Queued Runs in the order they will run, which the server gives. A Run
 * held by the Plan limits says when they reset. Each is a card that opens its Run drawer.
 */
export function QueueTab({ projectId }: { projectId: number }) {
  const runs = useProjectRuns(projectId)
  const now = useNow()
  if (runs.isPending) return <p>Reading…</p>
  if (runs.error) return <p role="alert">{runs.error.message}</p>
  const rows = queueRows(runs.data, now)
  if (rows.length === 0) return <p>The Queue is empty.</p>

  return (
    <ol className="run-list" aria-label="Queue">
      {rows.map((row) => (
        <li key={row.runId}>
          <button className="run-card" onClick={() => openRunDrawer(row.runId)}>
            <strong>
              {row.position}. {row.taskTitle}
            </strong>
            <small>{row.workflowName}</small>
            <small>
              {row.heldBy ? `Held by: ${row.heldBy}` : 'Waiting its turn'}
              {' · '}
              {row.waited}
            </small>
            {row.resetAt && <small>Plan limits reset at {row.resetAt}</small>}
          </button>
        </li>
      ))}
    </ol>
  )
}
