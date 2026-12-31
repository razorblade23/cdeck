/**
 * Intake (ADR-0082) as the pages read it: which Tasks are in it, which have a Card there, and
 * whether the text you would take a Task on by is the one on screen.
 */

import type { Task } from './api'
// The `.ts` extension lets node's test runner load this file.
import { matchesLabels } from './labelFilter.ts'

type Named = Pick<Task, 'id' | 'number' | 'title'>

/**
 * The Task that puts this one in Intake: the topmost of it and its Parent Tasks that is in that
 * Column, which taking on brings it along. Null for a Task that is not in Intake, or is in Done.
 */
export function intakeHolder(
  task: Pick<Task, 'id' | 'number' | 'title' | 'column' | 'ancestors'>,
): Named | null {
  if (task.column === 'done') return null
  return [...(task.ancestors ?? []), task].find((one) => one.column === 'intake') ?? null
}

/** Whether a Task stored in Intake has a Card there: one inside a Parent Task in Intake has none. */
const hasIntakeCard = (task: Pick<Task, 'ancestors'>) =>
  task.ancestors?.at(-1)?.column !== 'intake'

/** The Cards of Intake, among the Tasks stored there. */
export function intakeCards<T extends Pick<Task, 'ancestors'>>(tasks: T[]): T[] {
  return tasks.filter(hasIntakeCard)
}

/**
 * Whether an open Intake is to be folded, its last Task having left. Not on a board still being
 * read: another Project's, or one kept from an earlier visit, which may lack what has arrived.
 */
export function emptiedIntake(board: {
  loaded: boolean
  hasIntake: boolean
  isPlaceholderData: boolean
  isFetching: boolean
}): boolean {
  return board.loaded && !board.hasIntake && !board.isPlaceholderData && !board.isFetching
}

type Filterable = Pick<Task, 'id' | 'column' | 'ancestors' | 'labels'>

/**
 * Intake narrowed to the Tasks with every chosen Label, from the Tasks stored there, Child Tasks
 * included: a matching one without a Card comes right after the Task that holds it. `total` is
 * how many it would show if all of them matched.
 */
export function filterIntake<T extends Filterable>(
  tasks: T[],
  chosen: readonly string[],
): { cards: T[]; total: number } {
  const places = new Map(tasks.map((task, index) => [task.id, index]))
  const at = (task: T, index: number) => {
    if (hasIntakeCard(task)) return index
    const holder = task.ancestors?.find((one) => one.column === 'intake')
    return (holder ? (places.get(holder.id) ?? tasks.length) : tasks.length) + 0.5 + index / 1e6
  }
  const cards = tasks
    .map((task, index) => ({ task, key: at(task, index) }))
    .filter(({ task }) => matchesLabels(task, chosen))
    .sort((a, b) => a.key - b.key)
    .map(({ task }) => task)
  return { cards, total: tasks.length }
}

type Said = { author?: string | null; text: string }
type Approved = { title: string; body?: string | null; comments?: Said[]; notes?: Said[] }

const said = (list: readonly Said[] | undefined) =>
  (list ?? []).map((one) => [one.author ?? null, one.text])

/** Tells one text from another: all of what a Take on approves. */
export function textKey(approved: Approved): string {
  return JSON.stringify([
    approved.title,
    approved.body ?? '',
    said(approved.comments),
    said(approved.notes),
  ])
}

/**
 * Whether the Comments and Notes on screen are those of the approved text. A Local Task has no
 * Comments to read.
 */
export function sameText(
  approved: Approved,
  comments: readonly Said[] | undefined,
  notes: readonly Said[] | undefined,
): boolean {
  return (
    JSON.stringify([said(approved.comments), said(approved.notes)]) ===
    JSON.stringify([said(comments as Said[] | undefined), said(notes as Said[] | undefined)])
  )
}

/**
 * Where the reading of a Task in Intake stands: nothing can be pressed while it loads, nor once
 * the text is another than the one you were shown (`seen`) until you have read the new one.
 */
export function readState(reading: {
  loaded: boolean
  matches: boolean
  key: string | null
  seen: string | null
}): 'loading' | 'ready' | 'changed' {
  if (!reading.loaded) return 'loading'
  if (!reading.matches) return 'changed'
  if (reading.seen === null) return 'loading' // taken as seen at once, by the next render
  return reading.seen === reading.key ? 'ready' : 'changed'
}

/** What the panel says once a Task has been taken on. */
export function takenMessage(taken: {
  task: Pick<Task, 'column' | 'parent_id'>
  run: { workflow_name: string; state: string } | null
  no_run_reason: string | null
}): string {
  const where = taken.task.parent_id != null ? 'Open' : 'in Later'
  const { run } = taken
  if (run) {
    const began = run.state === 'queued' ? 'is Queued' : 'began'
    return `Taken on. It is ${where}, and ${run.workflow_name} ${began}.`
  }
  const why = taken.no_run_reason ? ` No Run began: ${taken.no_run_reason}` : ''
  return `Taken on. It is ${where}.${why}`
}
