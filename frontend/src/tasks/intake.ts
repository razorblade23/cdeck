/**
 * Intake (ADR-0082) as the pages read it: which Tasks are in it, which have a Card there, and
 * whether the text you would take a Task on by is the one on screen.
 */

import type { QueryClient } from '@tanstack/react-query'
import { taskNumber } from './taskNumber.ts'
import type { Task } from './api'
// The `.ts` extension lets node's test runner load this file.
import { hasIntakeCard, keyAfter, matchesLabels } from './labelFilter.ts'

type Named = Pick<Task, 'id' | 'number' | 'title'>

/**
 * The Task that puts this one in Intake: the topmost of it and its Parent Tasks that is in that
 * Column, which taking on brings it along. Null for a Task that is not in Intake, or is in Done.
 */
export function intakeHolder(
  task: Pick<Task, 'id' | 'number' | 'title' | 'column'> & Partial<Pick<Task, 'ancestors'>>,
): Named | null {
  if (task.column === 'done') return null
  return [...(task.ancestors ?? []), task].find((one) => one.column === 'intake') ?? null
}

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
    return keyAfter((holder && places.get(holder.id)) ?? tasks.length, index)
  }
  const cards = tasks
    .map((task, index) => ({ task, key: at(task, index) }))
    .filter(({ task }) => matchesLabels(task, chosen))
    .sort((a, b) => a.key - b.key)
    .map(({ task }) => task)
  return { cards, total: tasks.length }
}

type Said = { author?: string | null; text: string }
/** A Note as the approved text has it, or as the timeline reads it. */
type SaidNote = Said & {
  id?: number | null
  category?: string | null
  superseded_by?: string | null
  superseded?: { note_id: number | null; task_number: number | null } | null
}
type Approved = { title: string; body?: string | null; comments?: Said[]; notes?: SaidNote[] }

const said = (list: readonly Said[] | undefined) =>
  (list ?? []).map((one) => [one.author ?? null, one.text])

/**
 * As the approved text names it, which the two are compared by: a Note by its number alone, unlike
 * on the timeline (`noteMarks.supersededBy`), where its Task is needed to reach it.
 */
function supersededBy({ superseded_by, superseded }: SaidNote): string | null {
  if (superseded_by) return superseded_by
  if (!superseded) return null
  if (superseded.note_id != null) return `Note ${superseded.note_id}`
  return taskNumber(superseded.task_number!)
}

/** Their Category and Superseded mark belong to the Notes' text (ADR-0084). */
const saidNotes = (list: readonly SaidNote[] | undefined) =>
  (list ?? []).map((one) => [
    one.author ?? null,
    one.text,
    one.id ?? null,
    one.category ?? null,
    supersededBy(one),
  ])

/** Tells one text from another: all of what a Take on approves. */
export function textKey(approved: Approved): string {
  return JSON.stringify([
    approved.title,
    approved.body ?? '',
    said(approved.comments),
    saidNotes(approved.notes),
  ])
}

/**
 * Whether the Comments and Notes on screen are those of the approved text. A Local Task has no
 * Comments to read.
 */
export function sameText(
  approved: Approved,
  comments: readonly Said[] | undefined,
  notes: readonly SaidNote[] | undefined,
): boolean {
  return (
    JSON.stringify([said(approved.comments), saidNotes(approved.notes)]) ===
    JSON.stringify([said(comments as Said[] | undefined), saidNotes(notes)])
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

/**
 * What the Card of a Task in Intake, the opened Task and its row under its Parent Task say of its
 * Take on; null if there is nothing to say. `waiting` while cdeck is carrying it out, which names
 * the Parent Task it is taken along with.
 */
export function takeOnLine(task: Pick<Task, 'take_on'>): { waiting: boolean; text: string } | null {
  const take = task.take_on
  if (!take) return null
  if (take.state === 'taking_on') {
    const along = take.with_number == null ? '' : ` with ${taskNumber(take.with_number)}`
    return { waiting: true, text: `Taking on…${along}` }
  }
  return { waiting: false, text: `Not taken on: ${take.message}` }
}

type TakeOnState = NonNullable<Task['take_on']>

/** `task` with the mark, if it is the Task pressed and still in Intake. */
const marked = <T extends Pick<Task, 'id' | 'column'>>(task: T, id: number, take_on: TakeOnState) =>
  task.id === id && task.column === 'intake' ? { ...task, take_on } : task

/**
 * Marks the Task with what an accepted press of Take on answered, in every Board and Task read so
 * far. A reading under way began before that answer, so it is dropped, and can't take the mark off.
 * Then all of it is read again, which decides, and is not waited for.
 */
export async function markTakeOn(queryClient: QueryClient, taskId: number, take_on: TakeOnState) {
  const boards = { queryKey: ['board'] } // under which the Tasks read by themselves are too
  await queryClient.cancelQueries(boards)
  queryClient.setQueriesData<Partial<Task> & { intake?: Task[] }>(boards, (data) => {
    if (!data) return data
    if (data.intake) {
      return { ...data, intake: data.intake.map((task) => marked(task, taskId, take_on)) }
    }
    return marked(data as Task, taskId, take_on)
  })
  void queryClient.invalidateQueries(boards)
}

/**
 * Which of the buttons of a Task in Intake can be pressed. **Take on**, its menu entry included,
 * needs the text read; neither can while a press is on its way or the Task is being taken on.
 */
export function intakeButtons(
  task: Pick<Task, 'take_on'>,
  at: { state: ReturnType<typeof readState>; canTurnDown: boolean; pending: boolean },
): { takeOn: boolean; turnDown: boolean } {
  const busy = at.pending || takeOnLine(task)?.waiting === true
  return { takeOn: at.state === 'ready' && !busy, turnDown: at.canTurnDown && !busy }
}
