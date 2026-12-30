/** The rules of what the Task panel shows folded, shortened and at first. Pure, so they are tested. */
import type { Task } from './api'
import { unblockedFirst } from './blockers.ts'
import { namedTask } from './taskNumber.ts'

type Child = Task['children'][number]

/** How many lines of text a shortened Body shows. */
export const BODY_LINES = 8
/** How many lines a shortened Note or Comment in the timeline shows: fewer, as there can be many. */
export const TIMELINE_LINES = 5
/** The fewest lines worth hiding: a text only a little longer is shown whole. */
export const BODY_MIN_HIDDEN_LINES = 3

/**
 * Whether a text this high, in px, with lines of `lineHeight` px, is shortened to its first
 * `lines`.
 */
export function bodyIsCut(height: number, lineHeight: number, lines: number): boolean {
  // Half a pixel of rounding is not a line.
  return height + 0.5 >= (lines + BODY_MIN_HIDDEN_LINES) * lineHeight
}

/**
 * Whether the reader opened one of the `details` of a text since it was last measured, when those
 * in `closed` were closed. A text that grew by that must not be shortened, as one that grew by
 * itself is, such as by a diagram being drawn. One written as open was never seen closed.
 */
export function detailsOpened<D extends { open: boolean }>(
  closed: ReadonlySet<D>,
  details: Iterable<D>,
): boolean {
  for (const one of details) if (one.open && closed.has(one)) return true
  return false
}

/** A Task's Child Tasks, the unfinished ones first unblocked, and the done ones apart. */
export function splitChildren(task: Pick<Task, 'children' | 'blocked_child_ids'>): {
  unfinished: Child[]
  done: Child[]
} {
  return {
    unfinished: unblockedFirst(
      task.children.filter((child) => child.column !== 'done'),
      task.blocked_child_ids,
    ),
    done: task.children.filter((child) => child.column === 'done'),
  }
}

/**
 * Whether the Child Tasks show when the panel opens: not when all are done. With none yet they
 * count as shown, so that the first one added is seen.
 */
export function childTasksOpenAtFirst(task: Pick<Task, 'children'>): boolean {
  return task.children.length === 0 || task.children.some((child) => child.column !== 'done')
}

/** `T-40 The spec`, or `None` for a Task with no parent. */
export function parentSummary(task: Pick<Task, 'parent_id' | 'parent_number' | 'parent_title'>): string {
  if (task.parent_id == null) return 'None'
  return namedTask(task.parent_number, task.parent_title)
}

/** `2`, `None`, or with what the Task itself blocks: `None · blocks 3`. */
export function blockersSummary(task: Pick<Task, 'blocked_by' | 'blocks'>): string {
  const count = countSummary(task.blocked_by.length)
  return task.blocks.length > 0 ? `${count} · blocks ${task.blocks.length}` : count
}

/** A folded row's count: `3`, or `None`. */
export function countSummary(count: number): string {
  return count > 0 ? String(count) : 'None'
}

/** The title and body as they are typed, or as they were when **Edit** was pressed. */
export type TaskText = { title: string; body: string }

/** What an edit changed, and with a changed Body the Body it began from. */
type TextChanges = { title?: string; body?: string | null; body_from?: string }

/**
 * What to send of an edit: only the fields changed since **Edit** was pressed, so that a newer
 * title or Body is not overwritten. A blank Body is null. With a changed Body goes `body_from`, so
 * that the server keeps the path of a file added to it since. Null when nothing was changed.
 */
export function changedText(from: TaskText, draft: TaskText): TextChanges | null {
  const changes: TextChanges = {}
  if (draft.title !== from.title) changes.title = draft.title
  const body = (text: string) => (text.trim() === '' ? null : text)
  if (body(draft.body) !== body(from.body)) {
    changes.body = body(draft.body)
    changes.body_from = from.body
  }
  return Object.keys(changes).length > 0 ? changes : null
}

/**
 * Save an edit and then upload its files, in that order, so that each file's path is added after
 * the Body you saved. With no `changes`, only upload.
 */
export function saveThenUpload<Changes>(
  changes: Changes | null,
  save: (changes: Changes, then: () => void) => void,
  upload: () => void,
) {
  if (changes === null) upload()
  else save(changes, upload)
}
