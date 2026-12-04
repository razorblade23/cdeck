import { openRunDrawer } from '../workflows/overlays'
import { useProjectRuns } from '../workflows/api'
import { groupRuns } from '../workflows/projectRuns'
import { useNow } from '../useNow'

/**
 * The Project's Runs, grouped: At a Gate, Has questions, Running, Queued, then the most recent
 * finished. Each is a button that opens its Run drawer: a full-width card, which in the wide
 * layout lies in a row.
 */
export function RunsTab({ projectId }: { projectId: number }) {
  const runs = useProjectRuns(projectId)
  const now = useNow()
  if (runs.isPending) return <p>Reading…</p>
  if (runs.error) return <p role="alert">{runs.error.message}</p>
  const groups = groupRuns(runs.data, now)
  if (groups.length === 0) return <p>This Project has had no Runs.</p>

  return (
    <div className="run-stack">
      {groups.map((group) => (
        <section key={group.key} aria-label={group.title}>
          <h2 className="run-group-title">
            {group.title} ({group.rows.length})
          </h2>
          <ul className="run-list">
            {group.rows.map((row) => (
              <li key={row.runId}>
                <button className="run-card" onClick={() => openRunDrawer(row.runId)}>
                  <strong>{row.taskTitle}</strong>
                  <small>
                    {row.workflowName}
                    {row.stepKey && ` · ${row.stepKey}`}
                  </small>
                  <small>
                    <span className="run-state" data-state={row.state}>
                      {row.stateLabel}
                    </span>
                    {' · '}
                    {row.elapsed}
                  </small>
                </button>
              </li>
            ))}
          </ul>
        </section>
      ))}
    </div>
  )
}
