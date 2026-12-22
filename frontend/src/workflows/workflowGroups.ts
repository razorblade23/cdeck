import type { WorkflowRowView } from './workflowRows'

export type WorkflowGroup = { key: string; title: string; rows: WorkflowRowView[] }

const projectKey = (name: string) => `project:${name}`

/**
 * The rows of the Workflows tab by Project: a group for each Project, in the order of
 * `projectNames`, with the files that name only it, then Shared for those that name several, then
 * Other for the rest. Empty groups are left out, and rows keep their order.
 */
export function groupWorkflowRows(
  rows: WorkflowRowView[],
  projectNames: string[],
): WorkflowGroup[] {
  const projects = projectNames.map((name) => ({
    key: projectKey(name),
    title: name,
    rows: [] as WorkflowRowView[],
  }))
  const shared: WorkflowGroup = { key: 'shared', title: 'Shared', rows: [] }
  const other: WorkflowGroup = { key: 'other', title: 'Other', rows: [] }
  for (const row of rows) {
    const [first, ...more] = new Set(row.projects ?? [])
    const group = more.length > 0 ? shared : projects.find((p) => p.title === first)
    ;(group ?? other).rows.push(row)
  }
  return [...projects, shared, other].filter((group) => group.rows.length > 0)
}

/**
 * Whether a group of `groupWorkflowRows` is open: as you last left it, or else only if it is the
 * current Project's. `choices` holds only the groups you folded or opened, by their key.
 */
export function isGroupOpen(
  key: string,
  currentProject: string | null,
  choices: ReadonlyMap<string, boolean>,
): boolean {
  return choices.get(key) ?? (currentProject !== null && key === projectKey(currentProject))
}

/** What a folded group says it hides: the files that need attention, or nothing. */
export function attentionSummary(rows: WorkflowRowView[]): string {
  // A Draft for a new file is no file yet, so it is not an unusable one.
  const unusable = rows.filter((row) => !row.usable && !row.draftOnly).length
  const drafts = rows.filter((row) => row.draft !== null).length
  const warned = rows.filter((row) => row.warnings.length > 0).length
  return [
    unusable && `${unusable} not usable`,
    drafts && `${drafts} ${drafts === 1 ? 'Draft' : 'Drafts'}`,
    warned && `${warned} with warnings`,
  ]
    .filter(Boolean)
    .join(' · ')
}
