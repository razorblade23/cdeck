import { useState } from 'react'
import { useAllWorkflows } from '../workflows/api'
import { workflowRow } from '../workflows/workflowRows'
import { NewWorkflowDialog } from './FileDialogs'
import { WorkflowEditor } from './WorkflowEditor'

/** Every Workflow file, whatever the Project, or the one of them opened to be edited. */
export function WorkflowsTab() {
  const [openId, setOpenId] = useState<string | null>(null)
  if (openId !== null) {
    return (
      <WorkflowEditor
        key={openId}
        id={openId}
        onOpen={setOpenId}
        onClose={() => setOpenId(null)}
      />
    )
  }
  return (
    <div className="workflow-list">
      <NewWorkflow onCreated={setOpenId} />
      <WorkflowList onOpen={setOpenId} />
    </div>
  )
}

function NewWorkflow({ onCreated }: { onCreated: (id: string) => void }) {
  const [asking, setAsking] = useState(false)
  return (
    <>
      <button onClick={() => setAsking(true)}>New Workflow</button>
      {asking && <NewWorkflowDialog onCreated={onCreated} onCancel={() => setAsking(false)} />}
    </>
  )
}

/**
 * Each file is a card, which in the wide layout lies in a row of the grid; an invalid file is
 * listed with its error.
 */
function WorkflowList({ onOpen }: { onOpen: (id: string) => void }) {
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
            <button aria-label={`Edit ${row.name}`} onClick={() => onOpen(row.id)}>
              Edit
            </button>
          </li>
        )
      })}
    </ul>
  )
}
