import { useProjects } from '../projects/api'
import type { Task } from '../tasks/api'
import { offersWorkflow, trackRunsNoWorkflow } from './workflowButton'

/**
 * Whether the Task's Card has `▷ Run` and offers other Workflows: neither where the Track's Workflow
 * is `human`.
 */
export function useOffersWorkflows(task: Task): boolean {
  const project = useProjects().data?.find((p) => p.id === task.project_id)
  return offersWorkflow(task) && !trackRunsNoWorkflow(task.track, project?.tracks)
}
