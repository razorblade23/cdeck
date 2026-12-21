import type { WorkflowDraft, WorkflowOverview } from './api'
import { workflowRows, type WorkflowRowView } from './workflowRows.ts'
import { isMapping, parseCore } from './yamlValues.ts'

export type WorkflowGroup = { key: string; title: string; rows: WorkflowRowView[] }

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

/**
 * The rows of the Workflows tab by Project: a group for each Project, in the order of
 * `projectNames`, with the files that name only it, then Shared for those that name several, then
 * Other for the rest. A Draft for a new file goes by the Projects its text names. Empty groups
 * are left out, and rows keep their order.
 */
export function groupWorkflowRows(
  entries: WorkflowOverview[],
  drafts: WorkflowDraft[],
  projectNames: string[],
): WorkflowGroup[] {
  const projects = projectNames.map((name) => ({
    key: `project:${name}`,
    title: name,
    rows: [] as WorkflowRowView[],
  }))
  const shared: WorkflowGroup = { key: 'shared', title: 'Shared', rows: [] }
  const other: WorkflowGroup = { key: 'other', title: 'Other', rows: [] }
  for (const row of workflowRows(entries, drafts)) {
    const named = row.draftOnly
      ? textProjects(drafts.find((d) => d.file_id === row.id)!.text)
      : entries.find((e) => e.id === row.id)!.projects
    const [first, ...more] = new Set(named ?? [])
    const group = more.length > 0 ? shared : projects.find((p) => p.title === first)
    ;(group ?? other).rows.push(row)
  }
  return [...projects, shared, other].filter((group) => group.rows.length > 0)
}
