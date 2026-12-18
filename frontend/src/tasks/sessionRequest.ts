import type { OpenSessionRequest, SwapDestination } from './api'
import type { Answer } from './refusals'

export type Swap = { swap_out_task_id: number; swap_destination: SwapDestination }

/**
 * The request that opens a Session for `task`, or for a New session when it has no id: a Resume, or
 * a Start with `model` and `agent` (the key of an Agent) if chosen. A Resume sends neither, as it
 * runs with the model and Agent its conversation was started with, and Default sends none either.
 */
export function sessionRequest(
  task: { id: number | null; project_id: number },
  resume: boolean,
  model: string | null = null,
  agent: string | null = null,
): OpenSessionRequest {
  return {
    taskId: task.id,
    projectId: task.project_id,
    resume,
    stop_session_task_ids: [],
    ...(resume || model === null ? {} : { model }),
    ...(resume || agent === null ? {} : { agent }),
  }
}

// What a later answer adds to a request keeps all it asked for before, its model included.

export const withStarterSkill = (request: OpenSessionRequest, skill: string | null) => ({
  ...request,
  starter_skill: skill,
})

/**
 * Answers a refusal: a Swap, finishing the open Child Tasks of a Task a Swap sends to Done, or the
 * Queued Runs that move starts or Cancels.
 */
export const withAnswer = (request: OpenSessionRequest, answer: Answer): OpenSessionRequest => ({
  ...request,
  ...answer,
})

export const withStop = (request: OpenSessionRequest, taskIds: number[]) => ({
  ...request,
  stop_session_task_ids: taskIds,
})

/**
 * The request for a New session in a Project: a Local Task made for a Session that is sent no
 * prompt. It has no `taskId` yet, and takes no Starter skill. `model` and `agent` are as for a
 * Start.
 */
export function newSessionRequest(
  projectId: number,
  model: string | null = null,
  agent: string | null = null,
): OpenSessionRequest {
  return sessionRequest({ id: null, project_id: projectId }, false, model, agent)
}

/** Where a request is sent, and what it says: a New session, a Resume or a Start. */
export function requestTarget(request: OpenSessionRequest): { path: string; body: object } {
  const { taskId, projectId, resume, ...body } = request
  if (taskId === null) return { path: `/projects/${projectId}/new-session`, body }
  return { path: `/tasks/${taskId}/${resume ? 'resume' : 'start'}`, body }
}
