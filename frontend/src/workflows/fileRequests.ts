// The `.ts` extension lets node's test runner load this file.
import { apiGet, apiPost, apiPut } from '../api/client.ts'
import type { components } from '../api/schema'
import type { SaveConsent } from './saveRefusal'

export type WorkflowFile = components['schemas']['WorkflowFileRead']
export type WorkflowCheck = components['schemas']['WorkflowCheckRead']

// The requests that read and change one Workflow file. Paths are relative to /api, which the
// client adds.

const filePath = (id: string) => `/workflow-files/${encodeURIComponent(id)}`

export const getWorkflowFile = (id: string) => apiGet<WorkflowFile>(filePath(id))

export const validateWorkflowText = (id: string, text: string) =>
  apiPost<WorkflowCheck>(`${filePath(id)}/validate`, { text })

export const saveWorkflowFile = (
  id: string,
  vars: { text: string; version: string } & SaveConsent,
) => apiPut<WorkflowFile>(filePath(id), vars)
