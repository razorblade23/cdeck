import { useState } from 'react'
import { IconButton } from '../IconButton'
import { useProjects } from '../projects/api'
import type { Task } from '../tasks/api'
import { useTrackPicks, useWorkflows } from './api'
import { openDispatchSheet } from './overlays'
import { ProblemText } from './ProblemText'
import { runSheetWhy, trackRunButton } from './trackRun'
import { trackRunsNoWorkflow } from './workflowButton'

/**
 * `▷ Run`: begins the Workflow picked for the Task's Track, or Triage while it is untriaged,
 * through the Dispatch sheet. Where the Track has no pick or its pick is blocked it is disabled, its
 * tooltip saying why. **Run another Workflow…** lists the Workflows that name the Task's Project,
 * any of which can be Dispatched by hand; one that can't be used stays listed, disabled, with its
 * reason. Both are icons in the Card's action bar, and neither shows where the Track's Workflow is
 * `human`.
 */
export function WorkflowMenu({ task }: { task: Task }) {
  const taskId = task.id
  const [open, setOpen] = useState(false)
  const workflows = useWorkflows(taskId, open)
  const trackRuns = useTrackPicks(task.project_id)
  const project = useProjects().data?.find((p) => p.id === task.project_id)
  const run = trackRunButton(
    task,
    trackRuns.data?.find((entry) => entry.task_id === taskId),
  )
  if (trackRunsNoWorkflow(task.track, project?.tracks)) {
    // The list goes with its button, and stays closed if the button comes back.
    if (open) setOpen(false)
    return null
  }

  function dispatchTrackRun() {
    if (run.workflowId === null) return
    openDispatchSheet({
      taskId,
      taskTitle: task.title,
      workflowId: run.workflowId,
      why: runSheetWhy(task),
    })
  }

  const list = open && (
    <div
      role="group"
      aria-label="Workflows"
      className="card-expand workflow-list"
    >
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
            <small id={`workflow-${taskId}-${workflow.id}`}>
              <ProblemText message={workflow.unusable_reason} plain />
            </small>
          )}
        </div>
      ))}
    </div>
  )

  // Icons in the Card's action bar; why Run can't be used is in its tooltip.
  return (
    <>
      <IconButton
        icon="workflow"
        // Filled only while it can be used, so it doesn't vie with Start when it can't.
        variant={run.workflowId === null ? undefined : 'primary'}
        label="Run"
        detail={run.refusalReason ?? 'Begins the Workflow picked for its Track'}
        disabled={run.workflowId === null}
        onClick={dispatchTrackRun}
      />
      <IconButton
        icon="more"
        label="Run another Workflow…"
        expanded={open}
        onClick={() => setOpen(!open)}
      />
      {list}
    </>
  )
}
