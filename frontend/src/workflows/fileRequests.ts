// The `.ts` extension lets node's test runner load this file.
import { apiDelete, apiGet, apiPost, apiPut } from '../api/client.ts'
import type { components } from '../api/schema'
import type { KindSchema } from './kindChoices.ts'
import type { SaveConsent } from './saveRefusal'

export type WorkflowFile = components['schemas']['WorkflowFileRead']
export type WorkflowCheck = components['schemas']['WorkflowCheckRead']

// The requests that read and change Workflow files. Paths are relative to /api, which the
// client adds.

/** The key of the editor's queries, which aren't read again when the server tells of a change. */
export const FILE_KEY = 'workflow-file'

const filePath = (id: string) => `/workflow-files/${encodeURIComponent(id)}`

export const createWorkflowFile = (
  vars: Pick<
    components['schemas']['WorkflowCreate'],
    'id' | 'projects' | 'template' | 'text'
  > &
    Pick<SaveConsent, 'confirm_widening' | 'save_anyway'>,
) => apiPost<WorkflowFile>('/workflow-files', vars)

/**
 * Discard the Draft of a file. With `submitted`, the `created_at` of the Draft as it was read, a
 * Draft with any other is kept and the answer is 409 `draft_replaced`.
 */
export const discardWorkflowDraft = (fileId: string, submitted?: string) =>
  apiDelete(
    `/workflow-drafts/${encodeURIComponent(fileId)}` +
      (submitted ? `?submitted=${encodeURIComponent(submitted)}` : ''),
  )

export const renameWorkflowFile = (id: string, vars: components['schemas']['WorkflowRename']) =>
  apiPost<WorkflowFile>(`${filePath(id)}/rename`, vars)

/** With a `project`, the copy is for that one Project only. */
export const duplicateWorkflowFile = (
  id: string,
  vars: components['schemas']['WorkflowDuplicate'],
) => apiPost<WorkflowFile>(`${filePath(id)}/duplicate`, vars)

export const deleteWorkflowFile = (id: string, version: string) =>
  apiDelete(filePath(id), { version })

export const getWorkflowFile = (id: string) => apiGet<WorkflowFile>(filePath(id))

export const validateWorkflowText = (id: string, text: string) =>
  apiPost<WorkflowCheck>(`${filePath(id)}/validate`, { text })

export const saveWorkflowFile = (
  id: string,
  vars: { text: string; version: string } & SaveConsent,
) => apiPut<WorkflowFile>(filePath(id), vars)

/** The Workflow schema cdeck serves, as far as Add Step reads it. */
export type WorkflowPattern = components['schemas']['Pattern']

/** The Patterns cdeck serves: Steps that go together, to be added at once. */
export const getWorkflowPatterns = () => apiGet<WorkflowPattern[]>('/workflow-patterns')

export const getWorkflowSchema = () => apiGet<KindSchema>('/workflow-schema')
