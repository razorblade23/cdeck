import type { WorkflowDraftSummary } from './api'

export type SummaryLine = { label: string; items: string[] }

export type DraftSummaryView = {
  /** What changes in the Steps and the Projects, one line for each that has any. */
  lines: SummaryLine[]
  /** The Grants, MCP servers and Triggers it adds, in words: shown apart, as a warning. */
  widens: string[]
  /** Nothing changes: the Draft's text is the file's. */
  empty: boolean
  /** The file changed after the Draft was written: the summary is of the file as it is now. */
  stale: boolean
}

/** Why a new file's Draft is stale: the id it would take is taken. */
export function takenNameNote(name: string): string {
  return `A Workflow file named ${name} now exists, so saving this Draft as a new file will be refused.`
}

/**
 * The question asked before a stale Draft opens: what it was written against and what is lost; for
 * a new file's Draft, that its id is now taken.
 */
export function staleDraftQuestion(name: string, isNew = false): string {
  if (isNew) return `${takenNameNote(name)} Open it anyway?`
  return (
    `The Draft of "${name}" was written against an older version of the file. ` +
    'The summary will compare it with the file as it is now, and saving it would replace ' +
    'the changes made to the file since. Open it anyway?'
  )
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
  return {
    lines,
    widens: read.widens,
    empty: lines.length === 0 && read.widens.length === 0,
    stale: read.stale,
  }
}
