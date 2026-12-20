import type { WorkflowDraftSummary } from './api'

export type SummaryLine = { label: string; items: string[] }

export type DraftSummaryView = {
  /** What changes in the Steps and the Projects, one line for each that has any. */
  lines: SummaryLine[]
  /** The Grants, MCP servers and Triggers it adds, in words: shown apart, as a warning. */
  widens: string[]
  /** Nothing changes: the Draft's text is the file's. */
  empty: boolean
}

/** What a Draft's summary shows above the tree: only the lines that have something to say. */
export function draftSummary(read: WorkflowDraftSummary): DraftSummaryView {
  const all: SummaryLine[] = [
    { label: 'Steps added', items: read.steps_added },
    { label: 'Steps removed', items: read.steps_removed },
    { label: 'Steps changed', items: read.steps_changed },
    { label: 'Projects added', items: read.projects_added },
    { label: 'Projects removed', items: read.projects_removed },
  ]
  const lines = all.filter((line) => line.items.length > 0)
  return { lines, widens: read.widens, empty: lines.length === 0 && read.widens.length === 0 }
}
