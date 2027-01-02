// The faults that exist now, each with the Task that is to fix it (docs/testing.md#page-rules). The
// Task that fixes one takes it off this list: a listed fault that is gone fails the tests.
import type { Fault, Rule } from './rules.ts'

export type Width = 'phone' | 'desktop'

export type KnownFailure = {
  task: string
  /** As `pages.ts` names it. */
  page: string
  rule: Rule
  /** As the failure's message names them. Each of them must still fail. */
  controls: string[]
  /** Where it fails at one width alone. Sizes are checked at the phone's only. */
  width?: Width
}

export const KNOWN_FAILURES: KnownFailure[] = [
  { task: 'T-1225', page: 'Read-only Terminal', rule: 'tab', controls: ['Shift+Tab does not leave textbox "Terminal input"', 'Tab does not leave textbox "Terminal input"'] },
  { task: 'T-1246', page: 'Task panel', rule: 'tab', controls: ['Shift+Tab reaches controls behind aside "Task details"', 'Tab reaches controls behind aside "Task details"'], width: 'phone' },
  { task: 'T-1254', page: 'Cancelled Child Run', rule: 'size', controls: ['button "Open the Parent Run"'] },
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
  { task: 'T-1290', page: 'Quick capture', rule: 'size', controls: ['button "Cancel"', 'button "Capture"'] },
  { task: 'T-1290', page: 'Quick capture', rule: 'tab', controls: ['Shift+Tab reaches controls behind dialog "Quick capture"', 'Tab reaches controls behind dialog "Quick capture"'] },
  { task: 'T-1291', page: 'Archived projects', rule: 'focus', controls: ['opening Archived projects from the menu'] },
  { task: 'T-1291', page: 'Inbox', rule: 'focus', controls: ['opening Inbox from the menu'], width: 'phone' },
  { task: 'T-1291', page: 'Settings', rule: 'focus', controls: ['opening Settings from the menu'] },
  { task: 'T-1292', page: 'Step panel', rule: 'focus', controls: ['closing it by Done'] },
  { task: 'T-1292', page: 'Step panel', rule: 'tab', controls: ['Shift+Tab reaches controls behind dialog "Gate go"', 'Tab reaches controls behind dialog "Gate go"'] },
  { task: 'T-1292', page: 'Step panel', rule: 'tab', controls: ['Tab reaches controls behind group "Save"'], width: 'desktop' },
  { task: 'T-1292', page: 'Workflow editor', rule: 'focus', controls: ['opening a file'] },
  { task: 'T-1292', page: 'Workflow editor', rule: 'size', controls: ['summary "More · N"'] },
  { task: 'T-1292', page: 'Workflow editor', rule: 'tab', controls: ['Tab reaches controls behind group "Save"'] },
  { task: 'T-1292', page: 'Workflow settings', rule: 'focus', controls: ['closing it by Done'] },
  { task: 'T-1292', page: 'Workflow settings', rule: 'tab', controls: ['Shift+Tab reaches controls behind dialog "Workflow settings"', 'Tab reaches controls behind dialog "Workflow settings"'] },
  { task: 'T-1292', page: 'Workflow settings', rule: 'tab', controls: ['Tab reaches controls behind group "Save"'], width: 'desktop' },
  { task: 'T-1293', page: 'Gate answered', rule: 'focus', controls: ['answering the Gate'] },
  { task: 'T-1294', page: 'Task panel', rule: 'focus', controls: ['closing it by Close'], width: 'phone' },
  { task: 'T-1295', page: 'Blocked view', rule: 'size', controls: ['button "Archive project"', 'button "Labels"', 'button "N open ideas"'] },
  { task: 'T-1295', page: 'Board', rule: 'size', controls: ['button "Archive project"', 'button "Labels"', 'button "N open ideas"'] },
  { task: 'T-1295', page: 'Labels filter', rule: 'size', controls: ['button "Archive project"', 'button "Labels"', 'button "N open ideas"', 'button "enhancement"'] },
  { task: 'T-1296', page: 'Blocked view', rule: 'size', controls: ['button "T-N"'] },
  { task: 'T-1296', page: 'Desk', rule: 'size', controls: ['button "Open T-N Sample Task with a Run"', 'button "Open T-N Task that waits for a Track change"', 'button "Open T-N Task whose Escalate kept the Track"', 'button "Open T-N Task whose Run is polishing"', 'button "Open T-N Task whose review still blocks"'] },
  { task: 'T-1296', page: 'Run of a Repeat', rule: 'size', controls: ['button "T-N"'] },
  { task: 'T-1297', page: 'Cancelled Child Run', rule: 'size', controls: ['button "Child Run of sample on “Parent Task whose Child Runs were ca"', 'summary "Evidence"'] },
  { task: 'T-1297', page: 'Completed Run', rule: 'size', controls: ['link "This Workflow doesn\'t say which step reviews the work."', 'link "This Workflow doesn\'t say which step tests the work."', 'summary "Details"', 'summary "Evidence"'] },
  { task: 'T-1297', page: 'Gate answered', rule: 'size', controls: ['summary "Details"'] },
  { task: 'T-1297', page: 'Merge drawer', rule: 'size', controls: ['link "This Workflow doesn\'t say which step reviews the work."', 'link "This Workflow doesn\'t say which step tests the work."'] },
  { task: 'T-1297', page: 'Run of a Repeat', rule: 'size', controls: ['summary "Details"', 'summary "Pass N of N"', 'summary "Result"', 'summary "Running now"'] },
  { task: 'T-1298', page: 'Focus view', rule: 'size', controls: ['button "Done"', 'button "Show details"', 'button "Start"', 'button "Write a note"'] },
  { task: 'T-1299', page: 'Read-only Terminal', rule: 'size', controls: ['button "Ctrl"', 'button "Ctrl+C"', 'button "Down arrow"', 'button "Esc"', 'button "File"', 'button "Left arrow"', 'button "Newline"', 'button "Paste"', 'button "Right arrow"', 'button "Select text"', 'button "Shift+Tab"', 'button "Tab"', 'button "Up arrow"'] },
  { task: 'T-1299', page: 'Terminal page', rule: 'size', controls: ['button "Ctrl"', 'button "Ctrl+C"', 'button "Down arrow"', 'button "Esc"', 'button "File"', 'button "Left arrow"', 'button "Newline"', 'button "Paste"', 'button "Right arrow"', 'button "Select text"', 'button "Shift+Tab"', 'button "Tab"', 'button "Up arrow"'] },
  { task: 'T-1300', page: 'Archived projects', rule: 'size', controls: ['button "Back to board"'] },
  { task: 'T-1301', page: 'New Task form', rule: 'focus', controls: ['closing it by Cancel'] },
]

/** What is wrong with what was found on the pages checked, one line each. */
export function againstKnown(
  found: Record<string, Fault[]>,
  width: Width,
  known: KnownFailure[] = KNOWN_FAILURES,
): string[] {
  const wrong: string[] = []
  for (const [page, faults] of Object.entries(found)) {
    const listed = known.filter(
      (k) => k.page === page && (k.width ?? (k.rule === 'size' ? 'phone' : width)) === width,
    )
    const isListed = (f: Fault) =>
      listed.some((k) => k.rule === f.rule && k.controls.includes(f.control))
    for (const f of faults.filter((f) => !isListed(f))) {
      const detail = f.detail ? `. ${f.detail}` : ''
      wrong.push(`New fault: page "${page}", rule ${f.rule}, control: ${f.control} (${width})${detail}`)
    }
    for (const k of listed) {
      for (const control of k.controls) {
        if (faults.some((f) => f.rule === k.rule && f.control === control)) continue
        wrong.push(
          `Passes now: page "${page}", rule ${k.rule}, control: ${control} (${width}). ` +
            `Take it off the known failures (${k.task}).`,
        )
      }
    }
  }
  return wrong
}
