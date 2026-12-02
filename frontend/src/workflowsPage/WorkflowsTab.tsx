import { useAllWorkflows } from '../workflows/api'
import { workflowRow } from '../workflows/workflowRows'

/**
 * Every Workflow file, whatever the Project, read-only. Each is a card, which in the wide layout
 * lies in a row of the grid; an invalid file is listed with its error.
 */
export function WorkflowsTab() {
  const workflows = useAllWorkflows()
  if (workflows.isPending) return <p>Reading…</p>
  if (workflows.error) return <p role="alert">{workflows.error.message}</p>
  if (workflows.data.length === 0) return <p>There are no Workflow files.</p>

  return (
    <ul className="run-list">
      {workflows.data.map((entry) => {
        const row = workflowRow(entry)
        return (
          <li key={row.id} className="workflow-card" data-usable={row.usable}>
            <strong>{row.name}</strong>
            {row.description && <small>{row.description}</small>}
            <small>Projects: {row.projects}</small>
            <small>
              <span className="workflow-status" data-usable={row.usable}>
                {row.statusLabel}
              </span>
            </small>
            {row.problem && (
              <small role="alert" className="workflow-problem">
                {row.problem}
              </small>
            )}
            {row.trigger && (
              <small>
                Trigger <code>{row.trigger.label}</code>{' '}
                <span className="workflow-trigger" data-state={row.trigger.state}>
                  {row.trigger.stateLabel}
                </span>
                {row.triggerNote && ` · ${row.triggerNote}`}
              </small>
            )}
          </li>
        )
      })}
    </ul>
  )
}
