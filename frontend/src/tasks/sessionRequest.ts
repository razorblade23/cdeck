import type { OpenSessionRequest, SwapDestination, Task } from './api'

export type Swap = { swap_out_task_id: number; swap_destination: SwapDestination }

/**
 * The request that opens a Session for `task`: a Resume, or a Start with `model` if one was
 * chosen. A Resume sends no model, as it runs with the one its conversation was started with, and
 * Default sends none either.
 */
export function sessionRequest(
  task: Pick<Task, 'id' | 'project_id'>,
  resume: boolean,
  model: string | null = null,
): OpenSessionRequest {
  return {
    taskId: task.id,
    projectId: task.project_id,
    resume,
    stop_session_task_ids: [],
    ...(resume || model === null ? {} : { model }),
  }
}

// What a later answer adds to a request keeps all it asked for before, its model included.

export const withStarterSkill = (request: OpenSessionRequest, skill: string | null) => ({
  ...request,
  starter_skill: skill,
})

export const withSwap = (request: OpenSessionRequest, swap: Swap) => ({ ...request, ...swap })

export const withStop = (request: OpenSessionRequest, taskIds: number[]) => ({
  ...request,
  stop_session_task_ids: taskIds,
})
