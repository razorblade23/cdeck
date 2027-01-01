import type { Note } from './api.ts'
import { NOTE_CATEGORIES, type CategoryOrPlain } from './noteCategory.ts'
import { taskNumber } from './taskNumber.ts'

/**
 * The Categories to filter a Task's Notes by, in their fixed order, with `plain` last where a Note
 * has none. Empty, and so no filters, unless the Notes have two or more Categories between them.
 */
export function categoryFilters(notes: readonly Pick<Note, 'category'>[]): CategoryOrPlain[] {
  const present = new Set(notes.map((note) => note.category))
  const categories: CategoryOrPlain[] = NOTE_CATEGORIES.filter((one) => present.has(one))
  if (categories.length < 2) return []
  return present.has(null) ? [...categories, 'plain'] : categories
}

/** Whether a Note shows with these filters pressed. With none pressed, every Note does. */
export function passesFilters(
  note: Pick<Note, 'category'>,
  chosen: readonly CategoryOrPlain[],
): boolean {
  return chosen.length === 0 || chosen.includes(note.category ?? 'plain')
}

/** What superseded a Note, as it is named, and where its link leads. */
export type SupersededBy = { name: string } & ({ noteId: number } | { taskId: number })

/**
 * A Note of another Task than the superseded one is named with its Task, as that is what you open
 * to reach it. The text you approve names it by its number alone (`intake.ts`).
 */
export function supersededBy(note: Pick<Note, 'task_id' | 'superseded'>): SupersededBy | null {
  const mark = note.superseded
  if (!mark) return null
  const task = taskNumber(mark.task_number)
  if (mark.note_id === null) return { name: task, taskId: mark.task_id }
  // A Note of another Task is reached by opening that Task.
  if (mark.task_id !== note.task_id) {
    return { name: `Note ${mark.note_id} of ${task}`, taskId: mark.task_id }
  }
  return { name: `Note ${mark.note_id}`, noteId: mark.note_id }
}

/**
 * What you typed to say what supersedes a Note: a Note by its number, as `245` or `Note 245`, or a
 * Task as `T-99`. Null where it is neither.
 */
export function parseSuperseder(
  typed: string,
): { noteId: number } | { taskNumber: number } | null {
  const found = /^\s*(?:(t-)|note\s*)?(\d{1,15})\s*$/i.exec(typed)
  if (!found) return null
  const number = Number(found[2])
  return found[1] ? { taskNumber: number } : { noteId: number }
}
