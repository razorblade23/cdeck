// The `.ts` extension lets node's test runner load this file.
import { apiGet, apiPost } from '../api/client.ts'
import type { ApprovedIssue, AskingReply, Run } from './api'

// The Run requests the Workflow hooks make. Paths are relative to /api, which the client adds.

export const retryRun = (
  runId: number,
  vars: {
    limits: { minutes?: number; usd?: number; turns?: number }
    approved: ApprovedIssue | null
  },
) => apiPost<Run>(`/runs/${runId}/retry`, vars)

export const acceptRun = (runId: number, vars: { approved: ApprovedIssue | null }) =>
  apiPost<Run>(`/runs/${runId}/accept`, vars)

export const answerRun = (runId: number, vars: { answer: string; note: string | null }) =>
  apiPost<Run>(`/runs/${runId}/answer`, vars)

export const replyToAsking = (runId: number, vars: AskingReply) =>
  apiPost<Run>(`/runs/${runId}/asking`, vars)

export const steerRun = (runId: number, vars: { attemptId: number; text: string }) =>
  apiPost<Run>(`/runs/${runId}/steer`, { attempt_id: vars.attemptId, text: vars.text })

export const getIssueChange = (runId: number) =>
  apiGet<{ changed: boolean | null }>(`/runs/${runId}/issue-change`)

export const getRunIssue = (runId: number) => apiGet<ApprovedIssue>(`/runs/${runId}/issue`)

export const resumeAttempt = (runId: number, attemptId: number) =>
  apiPost(`/runs/${runId}/attempts/${attemptId}/resume`, {})
