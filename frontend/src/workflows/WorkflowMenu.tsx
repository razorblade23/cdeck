import { useState } from 'react'
import { useWorkflows } from './api'
import { openDispatchSheet } from './overlays'

/**
 * `▷ Workflow`: the Workflows that name the Task's Project. One that can't be used stays in the
 * list, disabled, with its reason. Picking one opens the Dispatch sheet.
 */
export function WorkflowMenu({ taskId, taskTitle }: { taskId: number; taskTitle: string }) {
  const [open, setOpen] = useState(false)
  const workflows = useWorkflows(taskId, open)
  return (
    <div style={{ display: 'grid', justifyItems: 'start', gap: '0.4rem' }}>
      <button type="button" aria-expanded={open} onClick={() => setOpen(!open)}>
        ▷ Workflow
      </button>
      {open && (
        <div role="group" aria-label="Workflows" style={{ display: 'grid', gap: '0.4rem' }}>
          {workflows.isPending && <small>Reading…</small>}
          {workflows.error && <small role="alert">{workflows.error.message}</small>}
          {workflows.data?.length === 0 && <small>No Workflow names this Project.</small>}
          {workflows.data?.map((workflow) => (
            <div key={workflow.id} style={{ display: 'grid', gap: '0.1rem' }}>
              <button
                type="button"
                disabled={!workflow.usable}
                title={workflow.description ?? undefined}
                aria-describedby={workflow.usable ? undefined : `workflow-${taskId}-${workflow.id}`}
                onClick={() => {
                  setOpen(false)
                  openDispatchSheet({ taskId, taskTitle, workflowId: workflow.id })
                }}
              >
                {workflow.name}
              </button>
              {workflow.unusable_reason && (
                <small id={`workflow-${taskId}-${workflow.id}`}>{workflow.unusable_reason}</small>
              )}
            </div>
          ))}
        </div>
      )}
    </div>
  )
}
