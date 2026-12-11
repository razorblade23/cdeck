import { useState } from 'react'
import type { Task } from '../tasks/api'
import { useTrackPicks, useWorkflows } from './api'
import { openDispatchSheet } from './overlays'
import { runSheetWhy, trackRunButton } from './trackRun'

/**
 * `▷ Run`: begins the Workflow picked for the Task's Track, or Triage while it is untriaged,
 * through the Dispatch sheet. Where the Track is `human` or its pick is blocked it is disabled and
 * says why. **Run another Workflow…** lists the Workflows that name the Task's Project, any of
 * which can be Dispatched by hand; one that can't be used stays listed, disabled, with its reason.
 */
export function WorkflowMenu({ task }: { task: Task }) {
  const taskId = task.id
  const [open, setOpen] = useState(false)
  const workflows = useWorkflows(taskId, open)
  const trackRuns = useTrackPicks(task.project_id)
  const run = trackRunButton(
    task,
    trackRuns.data?.find((entry) => entry.task_id === taskId),
  )
  return (
    <div style={{ display: 'grid', justifyItems: 'start', gap: '0.4rem' }}>
      <button
        type="button"
        data-variant="primary"
        disabled={run.workflowId === null}
        aria-describedby={run.refusalReason ? `track-run-${taskId}` : undefined}
        onClick={() => {
          if (run.workflowId === null) return
          openDispatchSheet({
            taskId,
            taskTitle: task.title,
            workflowId: run.workflowId,
            why: runSheetWhy(task),
          })
        }}
      >
        ▷ Run
      </button>
      {run.refusalReason && (
        <small id={`track-run-${taskId}`} style={{ overflowWrap: 'anywhere' }}>
          {run.refusalReason}
        </small>
      )}
      <button type="button" aria-expanded={open} onClick={() => setOpen(!open)}>
        Run another Workflow…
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
                  openDispatchSheet({ taskId, taskTitle: task.title, workflowId: workflow.id })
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
