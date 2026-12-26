import type { Task } from './api'
import type { IconName } from '../icons'
import { runTone, type RowTone } from '../desk/deskView.ts'
import { runListLabel, type RunState } from '../workflows/runStates.ts'
import { COLUMN_LABELS } from './columns.ts'
import { taskNumber } from './taskNumber.ts'

/** One marker on a Parent Card: what it counts below the Task, at any depth, and what it means. */
export type InsideMarker = {
  kind: 'needs_you' | 'live_sessions' | 'runs_in_progress'
  count: number
  icon: IconName
  /** The tooltip, which is also what assistive technology reads. */
  meaning: string
}

const plural = (count: number, one: string, many: string) => (count === 1 ? one : many)

/**
 * The markers a Parent Card shows, in the order that matters most: what needs you, then live
 * Sessions, then Runs in progress. Only those with something below the Task; empty for a Task
 * with nothing below it, or nothing going on there.
 */
export function insideMarkers(task: Pick<Task, 'inside'>): InsideMarker[] {
  const inside = task.inside
  if (!inside) return []
  const markers: InsideMarker[] = []
  if (inside.needs_you > 0) {
    const n = inside.needs_you
    markers.push({
      kind: 'needs_you',
      count: n,
      icon: 'needsInput',
      meaning: `${n} ${plural(n, 'Task', 'Tasks')} inside ${plural(n, 'needs', 'need')} you: a Session waiting on you, or a Run that needs you`,
    })
  }
  if (inside.live_sessions > 0) {
    const n = inside.live_sessions
    markers.push({
      kind: 'live_sessions',
      count: n,
      icon: 'terminal',
      meaning: `${n} live ${plural(n, 'Session', 'Sessions')} inside`,
    })
  }
  if (inside.runs_in_progress > 0) {
    const n = inside.runs_in_progress
    markers.push({
      kind: 'runs_in_progress',
      count: n,
      icon: 'workflow',
      meaning: `${n} ${plural(n, 'Run', 'Runs')} in progress inside`,
    })
  }
  return markers
}

/**
 * The Column of a Task as the pages name it. A Child Task outside Now and Done is stored in Later,
 * which means nothing to you: it is Open, inside its parent.
 */
export function placeName(task: Pick<Task, 'column' | 'parent_id'>): string {
  if (task.parent_id != null && task.column === 'later') return 'Open'
  return COLUMN_LABELS[task.column]
}

/** The states of a Child Task's latest Run that its row says in place of where the Task is. */
const ROW_RUN_STATES: RunState[] = ['queued', 'running', 'at_join', 'asking', 'at_gate', 'failed']

/**
 * What a Child Task's row says at its end: the state of its latest Run, with the tone to colour it
 * by, while that Run is unfinished or Failed; else where the Task is, with no tone. A Task in Done
 * is Done, whatever its Run.
 */
export function childPlace(
  child: Pick<Task['children'][number], 'column' | 'latest_run_state'>,
  parentId: number,
): { text: string; tone: RowTone | null } {
  const state = child.latest_run_state
  if (child.column !== 'done' && state && ROW_RUN_STATES.includes(state)) {
    return { text: runListLabel(state), tone: runTone(state) }
  }
  return { text: placeName({ column: child.column, parent_id: parentId }), tone: null }
}

/** The Parent Task a Card in Now says it is under, with its number to open it by; null for a Task with none. */
export function underParent(
  task: Pick<Task, 'parent_id' | 'parent_number' | 'parent_title'>,
): { id: number; number: string; title: string } | null {
  if (task.parent_id == null || task.parent_number == null || !task.parent_title) return null
  return { id: task.parent_id, number: taskNumber(task.parent_number), title: task.parent_title }
}

/** A line a Parent Task's Card, and its panel, say about where it stands. */
export type ParentNote = { kind: 'all_done' | 'issue_closed' | 'pull_request_merged'; text: string }

/**
 * What a Parent Task that is not in Done says about itself, and nothing moves it by itself: that
 * all of its Child Tasks are done, so it waits for you to finish it, and that its Issue closed or
 * its Pull request was merged while Child Tasks were still open, so Sync left it and them alone.
 * Empty for any other Task.
 */
export function parentNotes(
  task: Pick<Task, 'column' | 'child_progress' | 'issue_state' | 'merged_pull_request_url'>,
): ParentNote[] {
  const progress = task.child_progress
  if (!progress || task.column === 'done') return []
  const notes: ParentNote[] = []
  if (progress.done === progress.total) {
    notes.push({ kind: 'all_done', text: 'All Child Tasks are done. Finish it when you are ready.' })
  } else {
    if (task.issue_state === 'closed') {
      notes.push({
        kind: 'issue_closed',
        text: 'Its Issue is closed, but Child Tasks are still open, so it was not moved to Done.',
      })
    }
    if (task.merged_pull_request_url) {
      notes.push({
        kind: 'pull_request_merged',
        text: 'Its Pull request was merged, but Child Tasks are still open, so it was not moved to Done.',
      })
    }
  }
  return notes
}

/**
 * The Issue of a Linked Task that you finished in cdeck while it is still open on GitHub, which
 * Sync leaves open (cdeck writes nothing to GitHub). Null for a Task not in Done, a Local Task and
 * one whose Issue is closed.
 */
export function issueStillOpen(
  task: Pick<Task, 'column' | 'issue_url' | 'issue_number' | 'issue_state'>,
): { number: number; url: string } | null {
  if (task.column !== 'done' || !task.issue_url || task.issue_number == null) return null
  if (task.issue_state === 'closed') return null
  return { number: task.issue_number, url: task.issue_url }
}
