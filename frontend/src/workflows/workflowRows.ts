import type { WorkflowDraft, WorkflowOverview } from './api'
import { isMapping, parseCore } from './yamlValues.ts'

export type TriggerView = { label: string; state: string; stateLabel: string }

/** A Draft an Agent wrote for a file: kept for you to open, never run. */
export type DraftView = {
  reason: string
  taskNumber: number | null
  isNew: boolean
  /** The revision shown, which a discard names so that a newer one is kept. */
  createdAt: string
}

export type WorkflowRowView = {
  id: string
  /** The `name:` in the file, or else its id. */
  name: string
  /** The file's name with its extension, which the id comes from. */
  fileName: string
  description: string | null
  /** The Projects it names, or null where they can't be told. */
  projects: string[] | null
  usable: boolean
  statusLabel: string
  /** Why the file is not usable: its error. */
  problem: string | null
  /** What is worth knowing of a file that does not stop it being used. */
  warnings: string[]
  trigger: TriggerView | null
  /** What a Trigger that is not live means, where it is worth saying. */
  triggerNote: string | null
  /** The Draft waiting on this file, if any. */
  draft: DraftView | null
  /** A Draft for a file that is not there: the row is the Draft and nothing else. */
  draftOnly: boolean
  canEdit: boolean
  /** The Draft can be opened in the editor: for a file that is not there, to save as a new one. */
  canOpenDraft: boolean
  /** The Draft can be discarded: any row with a Draft, whether or not its file is there. */
  canDiscard: boolean
  /** A Draft or a file is never Dispatched from here. */
  canDispatch: false
}

const STATE_LABELS: Record<string, string> = {
  live: 'Live',
  disabled: 'Disabled',
  clashing: 'Clashing',
}

/** One row of the Workflows tab: what it shows, chosen from a file's entry. */
export function workflowRow(
  entry: WorkflowOverview,
  draft: WorkflowDraft | null = null,
): WorkflowRowView {
  const state = entry.trigger_state
  const trigger =
    entry.trigger_label && state
      ? { label: entry.trigger_label, state, stateLabel: STATE_LABELS[state] ?? state }
      : null
  return {
    id: entry.id,
    name: entry.name,
    fileName: entry.file_name,
    description: entry.description,
    projects: entry.projects,
    usable: entry.usable,
    statusLabel: entry.usable ? 'Usable' : 'Not usable',
    problem: entry.usable ? null : (entry.unusable_reason ?? 'The file is not valid.'),
    warnings: entry.warnings,
    trigger,
    triggerNote:
      state === 'clashing'
        ? 'Another Workflow for the same Project names this label, so neither fires.'
        : state === 'disabled'
          ? 'Switched off.'
          : null,
    draft: draft && draftView(draft),
    draftOnly: false,
    canEdit: true,
    canOpenDraft: draft !== null,
    canDiscard: draft !== null,
    canDispatch: false,
  }
}

function draftView(draft: WorkflowDraft): DraftView {
  return {
    reason: draft.reason,
    taskNumber: draft.task_number ?? null,
    isNew: draft.is_new,
    createdAt: draft.created_at,
  }
}

/** The Projects a Draft's text names, or null where they can't be told. */
function textProjects(text: string): string[] | null {
  try {
    const document = parseCore(text)
    if (document.errors.length > 0) return null
    const value: unknown = document.toJS()
    const listed = isMapping(value) ? value.projects : null
    return Array.isArray(listed) && listed.every((name) => typeof name === 'string')
      ? listed
      : null
  } catch {
    // An alias of nothing, or too many of them, only shows when the value is built.
    return null
  }
}

/** The row of a Draft whose file is not there. It is no Workflow: nothing to Trigger or edit. */
function draftRow(draft: WorkflowDraft): WorkflowRowView {
  return {
    id: draft.file_id,
    name: draft.file_id,
    fileName: draft.file_id,
    description: null,
    projects: textProjects(draft.text),
    usable: false,
    statusLabel: 'Draft',
    problem: null,
    warnings: [],
    trigger: null,
    triggerNote: null,
    draft: draftView(draft),
    draftOnly: true,
    canEdit: false,
    canOpenDraft: true,
    canDiscard: true,
    canDispatch: false,
  }
}

/**
 * The rows of the Workflows tab: each file, marked where it has a Draft, then a row for each
 * Draft whose file is not there.
 */
export function workflowRows(
  entries: WorkflowOverview[],
  drafts: WorkflowDraft[],
): WorkflowRowView[] {
  const byId = new Map(drafts.map((d) => [d.file_id, d]))
  const ids = new Set(entries.map((e) => e.id))
  return [
    ...entries.map((e) => workflowRow(e, byId.get(e.id) ?? null)),
    ...drafts.filter((d) => !ids.has(d.file_id)).map(draftRow),
  ]
}

/** What asking before a Draft is discarded says: what goes, and that the file is untouched. */
export function discardQuestion(row: Pick<WorkflowRowView, 'fileName' | 'draft'>): string {
  const kept = row.draft?.isNew ? 'No file is created.' : `${row.fileName} stays as it is on disk.`
  return `Discard the Draft of ${row.fileName}? The Draft is dropped and cannot be brought back. ${kept}`
}
