// The faults that exist now, each with the Task that is to fix it (docs/testing.md#page-rules). The
// Task that fixes one takes it off this list: a listed fault that is gone fails the tests.
import type { SurfaceName } from './pages.ts'
import type { Fault } from './rules.ts'

export type Width = 'phone' | 'desktop'

export type KnownFailure = {
  task: string
  /** As `pages.ts` names it. */
  page: SurfaceName
  /** Where it fails at one width alone. Sizes are checked at the phone's only. */
  width?: Width
} & (
  | {
      rule: 'focus' | 'tab'
      /** As the failure's message names them. Each of them must still fail. */
      controls: string[]
    }
  | {
      rule: 'size'
      /** The names as the message gives them, each with how many small controls have it. */
      controls: Record<string, number>
    }
)

export const KNOWN_FAILURES: KnownFailure[] = [
  { task: 'T-1225', page: 'Read-only Terminal', rule: 'tab', controls: ['Shift+Tab does not leave textbox "Terminal input"', 'Tab does not leave textbox "Terminal input"'] },
  { task: 'T-1246', page: 'Task panel', rule: 'tab', controls: ['Shift+Tab reaches controls behind aside "Task details"', 'Tab reaches controls behind aside "Task details"'], width: 'phone' },
  { task: 'T-1254', page: 'Cancelled Child Run', rule: 'size', controls: { 'button "Open the Parent Run"': 1 } },
  { task: 'T-1288', page: 'Board', rule: 'tab', controls: ['Tab reaches controls behind nav "Main"'], width: 'phone' },
  { task: 'T-1288', page: 'Desk', rule: 'tab', controls: ['Tab reaches controls behind nav "Main"'], width: 'phone' },
  { task: 'T-1288', page: 'Edit project', rule: 'tab', controls: ['Tab reaches controls behind nav "Main"'], width: 'phone' },
  { task: 'T-1288', page: 'Labels filter', rule: 'tab', controls: ['Tab reaches controls behind nav "Main"'], width: 'phone' },
  { task: 'T-1288', page: 'Menu', rule: 'tab', controls: ['Tab reaches controls behind nav "Main"'], width: 'phone' },
  { task: 'T-1288', page: 'Sessions drawer', rule: 'tab', controls: ['Tab reaches controls behind nav "Main"'], width: 'phone' },
  { task: 'T-1288', page: 'Settings', rule: 'tab', controls: ['Tab reaches controls behind nav "Main"'], width: 'phone' },
  { task: 'T-1288', page: 'Workflow editor', rule: 'tab', controls: ['Tab reaches controls behind nav "Main"'], width: 'phone' },
  { task: 'T-1288', page: 'New Task form', rule: 'tab', controls: ['Tab reaches controls behind nav "Main"'], width: 'phone' },
  { task: 'T-1289', page: 'Menu', rule: 'tab', controls: ['Shift+Tab reaches controls behind nav "More"', 'Tab reaches controls behind nav "More"'], width: 'desktop' },
  { task: 'T-1289', page: 'Menu', rule: 'tab', controls: ['Shift+Tab reaches controls behind nav "Menu"', 'Tab reaches controls behind nav "Menu"'], width: 'phone' },
  { task: 'T-1289', page: 'Sessions drawer', rule: 'tab', controls: ['Shift+Tab reaches controls behind section "Live Sessions"', 'Tab reaches controls behind section "Live Sessions"'] },
  { task: 'T-1289', page: 'Notifications menu', rule: 'tab', controls: ['Shift+Tab reaches controls behind section "Notifications"', 'Tab reaches controls behind section "Notifications"'], width: 'desktop' },
  { task: 'T-1290', page: 'Quick capture', rule: 'focus', controls: ['closing it by Escape'] },
  { task: 'T-1290', page: 'Quick capture', rule: 'size', controls: { 'button "Cancel"': 1, 'button "Capture"': 1 } },
  { task: 'T-1290', page: 'Quick capture', rule: 'tab', controls: ['Shift+Tab reaches controls behind dialog "Quick capture"', 'Tab reaches controls behind dialog "Quick capture"'] },
  { task: 'T-1291', page: 'Archived projects', rule: 'focus', controls: ['opening Archived projects from the menu'] },
  { task: 'T-1291', page: 'Inbox', rule: 'focus', controls: ['opening Inbox from the menu'], width: 'phone' },
  { task: 'T-1291', page: 'Settings', rule: 'focus', controls: ['opening Settings from the menu'] },
  { task: 'T-1292', page: 'Step panel', rule: 'focus', controls: ['closing it by Done'] },
  { task: 'T-1292', page: 'Step panel', rule: 'tab', controls: ['Shift+Tab reaches controls behind dialog "Gate go"', 'Tab reaches controls behind dialog "Gate go"'] },
  { task: 'T-1292', page: 'Step panel', rule: 'tab', controls: ['Tab reaches controls behind group "Save"'], width: 'desktop' },
  { task: 'T-1292', page: 'Workflow editor', rule: 'focus', controls: ['opening a file'] },
  { task: 'T-1292', page: 'Workflow editor', rule: 'size', controls: { 'summary "More · N"': 3 } },
  { task: 'T-1292', page: 'Workflow editor', rule: 'tab', controls: ['Tab reaches controls behind group "Save"'] },
  { task: 'T-1292', page: 'Workflow settings', rule: 'focus', controls: ['closing it by Done'] },
  { task: 'T-1292', page: 'Workflow settings', rule: 'tab', controls: ['Shift+Tab reaches controls behind dialog "Workflow settings"', 'Tab reaches controls behind dialog "Workflow settings"'] },
  { task: 'T-1292', page: 'Workflow settings', rule: 'tab', controls: ['Tab reaches controls behind group "Save"'], width: 'desktop' },
  { task: 'T-1293', page: 'Gate answered', rule: 'focus', controls: ['answering the Gate'] },
  { task: 'T-1294', page: 'Task panel', rule: 'focus', controls: ['closing it by Close'], width: 'phone' },
  { task: 'T-1295', page: 'Blocked view', rule: 'size', controls: { 'button "Archive project"': 1, 'button "Labels"': 1, 'button "N open ideas"': 1 } },
  { task: 'T-1295', page: 'Board', rule: 'size', controls: { 'button "Archive project"': 1, 'button "Labels"': 1, 'button "N open ideas"': 1 } },
  { task: 'T-1295', page: 'Labels filter', rule: 'size', controls: { 'button "Archive project"': 1, 'button "Labels"': 1, 'button "N open ideas"': 1, 'button "enhancement"': 1 } },
  { task: 'T-1296', page: 'Blocked view', rule: 'size', controls: { 'button "T-N"': 1 } },
  { task: 'T-1296', page: 'Desk', rule: 'size', controls: { 'button "Open T-N Sample Task with a Run"': 1, 'button "Open T-N Task that waits for a Track change"': 1, 'button "Open T-N Task whose Escalate kept the Track"': 1, 'button "Open T-N Task whose Run is polishing"': 1, 'button "Open T-N Task whose review still blocks"': 1 } },
  { task: 'T-1296', page: 'Run of a Repeat', rule: 'size', controls: { 'button "T-N"': 1 } },
  { task: 'T-1297', page: 'Cancelled Child Run', rule: 'size', controls: { 'button "Child Run of sample on “Parent Task whose Child Runs were ca"': 1, 'summary "Evidence"': 1 } },
  { task: 'T-1297', page: 'Completed Run', rule: 'size', controls: { 'link "This Workflow doesn\'t say which step reviews the work."': 1, 'link "This Workflow doesn\'t say which step tests the work."': 1, 'summary "Details"': 2, 'summary "Evidence"': 1 } },
  { task: 'T-1297', page: 'Gate answered', rule: 'size', controls: { 'summary "Details"': 1 } },
  { task: 'T-1297', page: 'Merge drawer', rule: 'size', controls: { 'link "This Workflow doesn\'t say which step reviews the work."': 1, 'link "This Workflow doesn\'t say which step tests the work."': 1 } },
  { task: 'T-1297', page: 'Run of a Repeat', rule: 'size', controls: { 'summary "Details"': 1, 'summary "Pass N of N"': 2, 'summary "Result"': 1, 'summary "Running now"': 1 } },
  { task: 'T-1298', page: 'Focus view', rule: 'size', controls: { 'button "Done"': 1, 'button "Show details"': 1, 'button "Start"': 1, 'button "Write a note"': 1 } },
  { task: 'T-1299', page: 'Read-only Terminal', rule: 'size', controls: { 'button "Ctrl"': 1, 'button "Ctrl+C"': 1, 'button "Down arrow"': 1, 'button "Esc"': 1, 'button "File"': 1, 'button "Left arrow"': 1, 'button "Newline"': 1, 'button "Paste"': 1, 'button "Right arrow"': 1, 'button "Select text"': 1, 'button "Shift+Tab"': 1, 'button "Tab"': 1, 'button "Up arrow"': 1 } },
  { task: 'T-1299', page: 'Terminal page', rule: 'size', controls: { 'button "Ctrl"': 1, 'button "Ctrl+C"': 1, 'button "Down arrow"': 1, 'button "Esc"': 1, 'button "File"': 1, 'button "Left arrow"': 1, 'button "Newline"': 1, 'button "Paste"': 1, 'button "Right arrow"': 1, 'button "Select text"': 1, 'button "Shift+Tab"': 1, 'button "Tab"': 1, 'button "Up arrow"': 1 } },
  { task: 'T-1300', page: 'Archived projects', rule: 'size', controls: { 'button "Back to board"': 1 } },
  { task: 'T-1301', page: 'New Task form', rule: 'focus', controls: ['closing it by Cancel'] },
  { task: 'T-1246', page: 'Runs dialog', rule: 'tab', controls: ['Shift+Tab reaches controls behind aside "Task details"', 'Tab reaches controls behind aside "Task details"'], width: 'phone' },
  { task: 'T-1288', page: 'Copy to Project dialog', rule: 'tab', controls: ['Tab reaches controls behind nav "Main"'], width: 'phone' },
  { task: 'T-1288', page: 'Dispatch sheet', rule: 'tab', controls: ['Tab reaches controls behind nav "Main"'], width: 'phone' },
  { task: 'T-1288', page: 'Duplicate dialog', rule: 'tab', controls: ['Tab reaches controls behind nav "Main"'], width: 'phone' },
  { task: 'T-1288', page: 'Rename dialog', rule: 'tab', controls: ['Tab reaches controls behind nav "Main"'], width: 'phone' },
  { task: 'T-1288', page: 'Renumber dialog', rule: 'tab', controls: ['Tab reaches controls behind nav "Main"'], width: 'phone' },
  { task: 'T-1288', page: 'Run children', rule: 'tab', controls: ['Tab reaches controls behind nav "Main"'], width: 'phone' },
  { task: 'T-1292', page: 'Copy to Project dialog', rule: 'tab', controls: ['Tab reaches controls behind group "Save"'] },
  { task: 'T-1292', page: 'Duplicate dialog', rule: 'tab', controls: ['Tab reaches controls behind group "Save"'] },
  { task: 'T-1292', page: 'Rename dialog', rule: 'tab', controls: ['Tab reaches controls behind group "Save"'] },
  { task: 'T-1303', page: 'Copy to Project dialog', rule: 'tab', controls: ['Shift+Tab reaches controls behind dialog "Copy polish.yaml to a Project"', 'Tab reaches controls behind dialog "Copy polish.yaml to a Project"'], width: 'phone' },
  { task: 'T-1303', page: 'Dispatch sheet', rule: 'tab', controls: ['Shift+Tab reaches controls behind dialog "Dispatch a Workflow"', 'Tab reaches controls behind dialog "Dispatch a Workflow"'] },
  { task: 'T-1303', page: 'Duplicate dialog', rule: 'tab', controls: ['Shift+Tab reaches controls behind dialog "Duplicate polish.yaml"', 'Tab reaches controls behind dialog "Duplicate polish.yaml"'], width: 'phone' },
  { task: 'T-1303', page: 'New Workflow dialog', rule: 'tab', controls: ['Shift+Tab reaches controls behind dialog "New Workflow"', 'Tab reaches controls behind dialog "New Workflow"'] },
  { task: 'T-1303', page: 'Promote Idea dialog', rule: 'tab', controls: ['Shift+Tab reaches controls behind dialog "Promote Idea"', 'Tab reaches controls behind dialog "Promote Idea"'], width: 'phone' },
  { task: 'T-1303', page: 'Rename dialog', rule: 'tab', controls: ['Shift+Tab reaches controls behind dialog "Rename polish.yaml"', 'Tab reaches controls behind dialog "Rename polish.yaml"'], width: 'phone' },
  { task: 'T-1303', page: 'Renumber dialog', rule: 'tab', controls: ['Shift+Tab reaches controls behind dialog ".renumber-dialog"', 'Tab reaches controls behind dialog ".renumber-dialog"'] },
  { task: 'T-1303', page: 'Run Next', rule: 'tab', controls: ['Shift+Tab reaches controls behind dialog "Run Next"', 'Tab reaches controls behind dialog "Run Next"'] },
  { task: 'T-1303', page: 'Run children', rule: 'tab', controls: ['Shift+Tab reaches controls behind dialog "Run children"', 'Tab reaches controls behind dialog "Run children"'] },
  { task: 'T-1303', page: 'Runs dialog', rule: 'tab', controls: ['Shift+Tab reaches controls behind dialog "Queued Runs"', 'Tab reaches controls behind dialog "Queued Runs"'] },
  { task: 'T-1304', page: 'Copy to Project dialog', rule: 'focus', controls: ['closing it by Cancel'] },
  { task: 'T-1304', page: 'Dispatch sheet', rule: 'focus', controls: ['closing it by Cancel'] },
  { task: 'T-1304', page: 'Duplicate dialog', rule: 'focus', controls: ['closing it by Cancel'] },
  { task: 'T-1304', page: 'New Workflow dialog', rule: 'focus', controls: ['closing it by Cancel'] },
  { task: 'T-1304', page: 'Promote Idea dialog', rule: 'focus', controls: ['closing it by Cancel'] },
  { task: 'T-1304', page: 'Rename dialog', rule: 'focus', controls: ['closing it by Cancel'] },
  { task: 'T-1304', page: 'Renumber dialog', rule: 'focus', controls: ['closing it by Cancel'] },
  { task: 'T-1304', page: 'Run Next', rule: 'focus', controls: ['closing it by Cancel'] },
  { task: 'T-1304', page: 'Run children', rule: 'focus', controls: ['closing it by Cancel'] },
  { task: 'T-1304', page: 'Runs dialog', rule: 'focus', controls: ['closing it by Keep the blocker'] },
  { task: 'T-1305', page: 'Dispatch sheet', rule: 'size', controls: { 'button "Cancel"': 1, 'button "Dispatch"': 1 } },
  { task: 'T-1305', page: 'Promote Idea dialog', rule: 'size', controls: { 'button "Add another Task"': 1, 'button "Cancel"': 1, 'button "Promote"': 1 } },
  { task: 'T-1305', page: 'Run Next', rule: 'size', controls: { 'button "Cancel"': 1, 'button "Run N Tasks"': 1 } },
  { task: 'T-1305', page: 'Run children', rule: 'size', controls: { 'button "Cancel"': 1, 'button "Run children"': 1 } },
  { task: 'T-1306', page: 'Select text layer', rule: 'focus', controls: ['closing it by Close'] },
  { task: 'T-1306', page: 'Select text layer', rule: 'tab', controls: ['Shift+Tab does not leave textbox "Terminal input"', 'Tab does not leave textbox "Terminal input"'] },
]

const widthOf = (k: KnownFailure, width: Width) => k.width ?? (k.rule === 'size' ? 'phone' : width)

/** What is wrong with what was found on the pages checked, one line each. */
export function againstKnown(
  found: Record<string, Fault[]>,
  width: Width,
  known: KnownFailure[] = KNOWN_FAILURES,
): string[] {
  const wrong: string[] = []
  for (const [page, faults] of Object.entries(found)) {
    const listed = known.filter((k) => k.page === page && widthOf(k, width) === width)
    const entryOf = (f: Fault) =>
      listed.find(
        (k) => k.rule === f.rule && (Array.isArray(k.controls) ? k.controls : Object.keys(k.controls)).includes(f.control),
      )
    const where = (rule: string, control: string) =>
      `page "${page}", rule ${rule}, control: ${control} (${width})`
    for (const f of faults.filter((f) => !entryOf(f))) {
      const detail = f.detail ? `. ${f.detail}` : ''
      const count = (f.count ?? 1) > 1 ? `, ${f.count} of them` : ''
      wrong.push(`New fault: ${where(f.rule, f.control)}${count}${detail}`)
    }
    for (const k of listed) {
      for (const control of Array.isArray(k.controls) ? k.controls : Object.keys(k.controls)) {
        const fault = faults.find((f) => f.rule === k.rule && f.control === control)
        if (!fault) {
          wrong.push(`Passes now: ${where(k.rule, control)}. Take it off the known failures (${k.task}).`)
        } else if (k.rule === 'size') {
          const [count, expected] = [fault.count ?? 1, k.controls[control]]
          if (count === expected) continue
          const said = `${where(k.rule, control)}: ${count} of them, ${expected} listed`
          wrong.push(
            count > expected
              ? `New fault: ${said} (${k.task})`
              : `Passes now: ${said}. Correct the known failures (${k.task}).`,
          )
        }
      }
    }
  }
  return wrong
}

/** The known failures that no check would ever look at, one line each. */
export function unmatched(
  known: KnownFailure[],
  groups: readonly { surfaces: readonly { name: string; width?: Width }[] }[],
): string[] {
  const surfaces = groups.flatMap((group) => group.surfaces)
  return known.flatMap((k) => {
    const named = surfaces.filter((surface) => surface.name === k.page)
    if (!named.length) return [`No page "${k.page}" is checked: correct the known failure of ${k.task}.`]
    if (k.rule === 'size' && k.width === 'desktop') {
      return [`A known failure of size is checked at the phone width alone: correct page "${k.page}" (${k.task}).`]
    }
    const width = k.rule === 'size' ? 'phone' : k.width
    return width && !named.some((s) => (s.width ?? width) === width)
      ? [`No page "${k.page}" is checked at the ${width} width: correct the known failure of ${k.task}.`]
      : []
  })
}
