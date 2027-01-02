// The `.ts` extension lets node's test runner load this file.
import type { components } from '../api/schema'
import { apiGet, apiPost } from '../api/client.ts'
import type { DispatchModel } from '../tasks/modelChoices.ts'
import type { ApprovedTaskText, AskingReply, Evidence, ParentRetry, Run } from './api'
import type { RunChildrenPlan } from './runChildren.ts'
import type { RunNextBegun, RunNextPlan } from './runNext.ts'
import type { RaisedLimits } from './failureDock'

// The Run requests the Workflow hooks make. Paths are relative to /api, which the client adds.

/** Dispatch a Workflow on a Task. A chosen model goes with its Agent; Default (null) sends none. */
export const dispatchRun = (
  taskId: number,
  vars: {
    workflowId: string
    approved: ApprovedTaskText | null
    model?: DispatchModel | null
  },
) =>
  apiPost<Run>(`/tasks/${taskId}/runs`, {
    workflow_id: vars.workflowId,
    approved: vars.approved,
    ...(vars.model != null && { model: vars.model.model, model_agent: vars.model.agent }),
  })

/** `▷ Run`: Dispatch the Workflow picked for the Task's Track. A chosen model goes with it. */
export const runOnTrack = (
  taskId: number,
  vars: { approved: ApprovedTaskText | null; model?: DispatchModel | null },
) =>
  apiPost<Run>(`/tasks/${taskId}/track-run`, {
    approved: vars.approved,
    ...(vars.model != null && { model: vars.model.model, model_agent: vars.model.agent }),
  })

export const retryRun = (
  runId: number,
  vars: {
    limits: RaisedLimits
    approved: ApprovedTaskText | null
    /** A Parent Run's Retry: each returning Child Run's Task id and the text approved for it. */
    children?: { [taskId: string]: ApprovedTaskText }
  },
) => apiPost<Run>(`/runs/${runId}/retry`, vars)

export const acceptRun = (runId: number, vars: { approved: ApprovedTaskText | null }) =>
  apiPost<Run>(`/runs/${runId}/accept`, vars)

export const answerRun = (runId: number, vars: components['schemas']['RunAnswer']) =>
  apiPost<Run>(`/runs/${runId}/answer`, vars)

export const replyToAsking = (runId: number, vars: AskingReply) =>
  apiPost<Run>(`/runs/${runId}/asking`, vars)

export const steerRun = (runId: number, vars: { attemptId: number; text: string }) =>
  apiPost<Run>(`/runs/${runId}/steer`, { attempt_id: vars.attemptId, text: vars.text })

export const extendRun = (runId: number, vars: { attemptId: number; minutes: number }) =>
  apiPost<Run>(`/runs/${runId}/extend`, { attempt_id: vars.attemptId, minutes: vars.minutes })

export const getIssueChange = (runId: number) =>
  apiGet<{ changed: boolean | null }>(`/runs/${runId}/text-change`)

export const getOldBranch = (runId: number) =>
  apiGet<{ blockers: { id: number; number: number; title: string }[] }>(`/runs/${runId}/old-branch`)

export const getEvidence = (runId: number) => apiGet<Evidence>(`/runs/${runId}/evidence`)

export const getParentRetry = (runId: number) =>
  apiGet<ParentRetry>(`/runs/${runId}/parent-retry`)

export const getRunText = (runId: number) => apiGet<ApprovedTaskText>(`/runs/${runId}/text`)

export const resumeAttempt = (runId: number, attemptId: number) =>
  apiPost<components['schemas']['TaskRead']>(`/runs/${runId}/attempts/${attemptId}/resume`, {})

/** What Run children would carry out on a Parent Task now, with the digest to send back. */
export const getRunChildren = (taskId: number) =>
  apiGet<RunChildrenPlan>(`/tasks/${taskId}/run-children`)

export type RunChildrenStart = {
  workflowId: string
  digest: string
  /** Whether to merge when all children are done. */
  merge: boolean
  /** Whether an Agent may resolve the Conflicts of combining, which a Gate then follows. */
  resolveConflicts: boolean
}

/** Begin Run children with the Workflow chosen, approving the plan the digest stands for. */
export const beginRunChildren = (taskId: number, vars: RunChildrenStart) =>
  apiPost<Run>(`/tasks/${taskId}/run-children`, {
    workflow_id: vars.workflowId,
    digest: vars.digest,
    merge: vars.merge,
    resolve_conflicts: vars.resolveConflicts,
  })

/** What Run Next would Dispatch on a Project now, with the digest to send back. */
export const getRunNext = (projectId: number) =>
  apiGet<RunNextPlan>(`/projects/${projectId}/run-next`)

/** Dispatch the ticked Tasks, approving the plan the digest stands for. */
export const beginRunNext = (projectId: number, vars: { taskIds: number[]; digest: string }) =>
  apiPost<RunNextBegun>(`/projects/${projectId}/run-next`, {
    task_ids: vars.taskIds,
    digest: vars.digest,
  })
