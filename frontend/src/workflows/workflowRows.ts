import type { WorkflowOverview } from './api'

export type TriggerView = { label: string; state: string; stateLabel: string }

export type WorkflowRowView = {
  id: string
  name: string
  description: string | null
  projects: string
  usable: boolean
  statusLabel: string
  /** Why the file is not usable: its error. */
  problem: string | null
  trigger: TriggerView | null
  /** What a Trigger that is not live means, where it is worth saying. */
  triggerNote: string | null
}

const STATE_LABELS: Record<string, string> = {
  live: 'Live',
  disabled: 'Disabled',
  clashing: 'Clashing',
}

/** One row of the Workflows tab: what it shows, chosen from a file's entry. */
export function workflowRow(entry: WorkflowOverview): WorkflowRowView {
  const state = entry.trigger_state
  const trigger =
    entry.trigger_label && state
      ? { label: entry.trigger_label, state, stateLabel: STATE_LABELS[state] ?? state }
      : null
  return {
    id: entry.id,
    name: entry.name,
    description: entry.description ?? null,
    projects: entry.projects?.join(', ') || 'Unknown',
    usable: entry.usable,
    statusLabel: entry.usable ? 'Usable' : 'Not usable',
    problem: entry.usable ? null : (entry.unusable_reason ?? 'The file is not valid.'),
    trigger,
    triggerNote:
      state === 'clashing'
        ? 'Another Workflow for the same Project names this label, so neither fires.'
        : state === 'disabled'
          ? 'Switched off.'
          : null,
  }
}
