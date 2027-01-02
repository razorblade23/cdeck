import { IconButton } from '../IconButton'
import type { Task } from '../tasks/api'
import { useTrackPicks, useWorkflows } from './api'
import { openDispatchSheet } from './overlays'
import { ProblemText } from './ProblemText'
import { runSheetWhy, trackRunButton } from './trackRun'

/**
 * `▷ Run`: begins the Workflow picked for the Task's Track, or Triage while it is untriaged,
 * through the Dispatch sheet. Where the Track has no pick or its pick is blocked it is disabled, its
 * tooltip saying why. It is outlined, never filled, so that it doesn't vie with Start.
 */
export function TrackRunButton({ task }: { task: Task }) {
  const trackRuns = useTrackPicks(task.project_id)
  const run = trackRunButton(
    task,
    trackRuns.data?.find((entry) => entry.task_id === task.id),
  )

  function dispatchTrackRun() {
    if (run.workflowId === null) return
    openDispatchSheet({
      taskId: task.id,
      taskTitle: task.title,
      workflowId: run.workflowId,
      why: runSheetWhy(task),
    })
  }

  return (
    <IconButton
      icon="workflow"
      variant="outline"
      label="Run"
      detail={run.refusalReason ?? 'Begins the Workflow picked for its Track'}
      disabled={run.workflowId === null}
      onClick={dispatchTrackRun}
    />
  )
}

/**
 * The Workflows that name the Task's Project, in the Card's menu: any of them can be Dispatched by
 * hand. One that can't be used stays listed, disabled, with its reason.
 */
export function WorkflowChoices({
  task,
  disabled,
  onPick,
}: {
  task: Task
  disabled: boolean
  /** Called first, to close the menu. */
  onPick: () => void
}) {
  const workflows = useWorkflows(task.id, true)
  if (workflows.isPending) return <small className="card-menu-note">Loading…</small>
  if (workflows.error) {
    return (
      <small role="alert" className="card-menu-note">
        {workflows.error.message}
      </small>
    )
  }
  if (workflows.data.length === 0) {
    return <small className="card-menu-note">No Workflow names this Project.</small>
  }
  return workflows.data.map((workflow) => {
    const reasonId = `workflow-${task.id}-${workflow.id}`
    return (
      <div key={workflow.id} className="card-menu-choice">
        <button
          type="button"
          className="card-menu-row"
          disabled={disabled || !workflow.usable}
          title={workflow.description ?? undefined}
          aria-describedby={workflow.unusable_reason ? reasonId : undefined}
          onClick={() => {
            onPick()
            openDispatchSheet({
              taskId: task.id,
              taskTitle: task.title,
              workflowId: workflow.id,
            })
          }}
        >
          {workflow.name}
        </button>
        {workflow.unusable_reason && (
          <small id={reasonId} className="card-menu-note">
            <ProblemText message={workflow.unusable_reason} plain />
          </small>
        )}
      </div>
    )
  })
}
