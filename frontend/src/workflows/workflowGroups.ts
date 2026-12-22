import type { WorkflowRowView } from './workflowRows'

export type WorkflowGroup = { key: string; title: string; rows: WorkflowRowView[] }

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
    key: `project:${name}`,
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
