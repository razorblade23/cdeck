/**
 * The Blocked view of the Board: which Tasks are on the map, what joins them, where each one goes in
 * its two forms, and what each says. Pure functions; `BlockedMap.tsx` draws them.
 */

import {
  SESSION_LABELS,
  SESSION_TONES,
  needsYouTone, runTone,
  type DeskData,
  type DeskRow,
  type RowTone,
} from '../desk/deskView.ts'
import { queuedShort, type HeldTask } from '../workflows/runSummary.ts'
import { isUnfinished, runListLabel, type RunState } from '../workflows/runStates.ts'
import type { CardTask, BoardColumnName } from './api'
import { blockedByNumbers, openBlockers } from './blockers.ts'
import { isOpenChild } from './childTasks.ts'
import { COLUMN_NAMES } from './columns.ts'
import { intakeHolder } from './intake.ts'
import { matchesLabels } from './labelFilter.ts'
import { placeName } from './parentCard.ts'
import { namedTask, taskNumber } from './taskNumber.ts'

export type MapTask = Pick<
  CardTask,
  | 'id'
  | 'number'
  | 'project_id'
  | 'title'
  | 'column'
  | 'parent_id'
  | 'parent_number'
  | 'labels'
  | 'blocked'
  | 'blocked_by'
  | 'blocked_child_ids'
  | 'children'
  | 'child_progress'
  | 'claim'
  | 'has_session'
  | 'session_state'
>

/** `to` waits for `from`: as its blocker, or as a Parent Task for its Child Task. */
export type MapLine = { from: number; to: number; kind: 'blocks' | 'child' }

/** A place in a layer: a Task, or the empty lane of the lines that pass the layer by. */
export type Cell<T> = { key: string; task: T | null }

/** A Task in the phone form, indented under the one it waits for. */
export type Row<T> = { task: T; indent: number }

export type MapGroup<T> = {
  /** The lowest Task number in it, by which equal groups are ordered. */
  first: number
  /** What is drawn: no line goes back to an earlier layer. */
  lines: MapLine[]
  layers: Cell<T>[][]
  rows: Row<T>[]
}

/** How far the phone form indents, in levels. Beyond it "Blocked by" says what waits for what. */
export const MAX_INDENT = 3

/** Compares Tasks, given by id, by their numbers. */
type ByNumber = (a: number, b: number) => number

const byNumberOf = (tasks: readonly MapTask[]): ByNumber => {
  const numbers = new Map(tasks.map((task) => [task.id, task.number]))
  return (a, b) => numbers.get(a)! - numbers.get(b)!
}

/**
 * The Tasks on the map of a Project, by number: each Blocked one that is not in Done, and each of
 * its blockers that is not, once. `board` is the one read with its Child Tasks. Tasks in Intake are
 * not on the Board: neither its `intake` is read, nor a Child Task inside a Parent Task there.
 */
export function mapTasks<T extends MapTask & Parameters<typeof intakeHolder>[0]>(
  board: Record<BoardColumnName, T[]>,
  projectId: number,
): T[] {
  const open = COLUMN_NAMES.flatMap((name) => board[name]).filter(
    (task) =>
      task.project_id === projectId &&
      task.column !== 'done' &&
      !intakeHolder(task),
  )
  const blocked = open.filter((task) => task.blocked)
  const wanted = new Set([
    ...blocked.map((task) => task.id),
    ...blocked.flatMap((task) => openBlockers(task).map((blocker) => blocker.id)),
  ])
  return open.filter((task) => wanted.has(task.id)).sort((a, b) => a.number - b.number)
}

/** What joins the Tasks on the map: blockers, and Child Tasks whose Parent Task is on it too. */
export function mapLines(tasks: readonly MapTask[]): MapLine[] {
  const ids = new Set(tasks.map((task) => task.id))
  return tasks.flatMap((task) => {
    const lines: MapLine[] = openBlockers(task)
      .filter((blocker) => ids.has(blocker.id))
      .map((blocker) => ({ from: blocker.id, to: task.id, kind: 'blocks' }))
    if (task.parent_id != null && ids.has(task.parent_id)) {
      lines.push({ from: task.id, to: task.parent_id, kind: 'child' })
    }
    return lines
  })
}

/** A Task that cdeck's words on the map may name: what its number opens, and its title if known. */
export type NamedOnMap = { id: number; title: string | undefined }

/**
 * Every Task the map's Tasks may name, by number: themselves, their ancestors, Child Tasks, blockers
 * and whose Session claims them. `tasks` are of one Project, where a number names one Task.
 */
export function tasksByNumber(
  tasks: readonly (MapTask & Pick<CardTask, 'ancestors'>)[],
): Map<number, NamedOnMap> {
  const found = new Map<number, NamedOnMap>()
  const add = (id: number, number: number, title: string | undefined) =>
    found.set(number, { id, title: title ?? found.get(number)?.title })
  for (const task of tasks) {
    const { claim } = task
    if (claim?.holder_task_number != null) {
      add(claim.holder_task_id, claim.holder_task_number, claim.holder_title ?? undefined)
    }
    for (const other of [...task.ancestors, ...task.children, ...task.blocked_by, task]) {
      add(other.id, other.number, other.title)
    }
  }
  return found
}

/** The other ends of the lines that leave each Task (`from`) or reach it (`to`), by number. */
function neighbours(
  lines: readonly MapLine[],
  at: 'from' | 'to',
  byNumber?: ByNumber,
): Map<number, number[]> {
  const found = new Map<number, number[]>()
  for (const line of lines) {
    const other = at === 'from' ? line.to : line.from
    found.set(line[at], [...(found.get(line[at]) ?? []), other])
  }
  if (byNumber) for (const list of found.values()) list.sort(byNumber)
  return found
}

/** Everything reached from a Task, itself included. */
function reached(start: number, next: (id: number) => readonly number[]): number[] {
  const seen = new Set([start])
  for (const at of seen) for (const other of next(at)) seen.add(other)
  return [...seen]
}

/** How many Blocked Tasks wait for each Task, directly or through others, each counted once. */
export function heldUp(
  tasks: readonly MapTask[],
  lines: readonly MapLine[],
): Map<number, number> {
  const waiting = neighbours(lines, 'from')
  const blocked = new Set(tasks.filter((task) => task.blocked).map((task) => task.id))
  return new Map(
    tasks.map(({ id }) => [
      id,
      reached(id, (at) => waiting.get(at) ?? []).filter((o) => o !== id && blocked.has(o)).length,
    ]),
  )
}

/** The lines without those that close a loop. The server refuses loops, so it normally drops none. */
function withoutLoops(
  ids: readonly number[],
  lines: readonly MapLine[],
  byNumber: ByNumber,
): MapLine[] {
  const after = neighbours(lines, 'from', byNumber)
  const closing = new Set<string>()
  const visited = new Map<number, 'open' | 'left'>()
  const visit = (id: number) => {
    visited.set(id, 'open')
    for (const other of after.get(id) ?? []) {
      if (visited.get(other) === 'open') closing.add(`${id}>${other}`)
      else if (!visited.has(other)) visit(other)
    }
    visited.set(id, 'left')
  }
  for (const id of ids) if (!visited.has(id)) visit(id)
  return lines.filter((line) => !closing.has(`${line.from}>${line.to}`))
}

/** Each Task's layer: its longest path from a Task with nothing before it. `lines` has no loop. */
function findLayers(ids: readonly number[], lines: readonly MapLine[]): Map<number, number> {
  const before = neighbours(lines, 'to')
  const layers = new Map<number, number>()
  const find = (id: number): number => {
    const known = layers.get(id)
    if (known !== undefined) return known
    const layer = Math.max(-1, ...(before.get(id) ?? []).map(find)) + 1
    layers.set(id, layer)
    return layer
  }
  ids.forEach(find)
  return layers
}

const taskKey = (id: number) => `task-${id}`

/**
 * The cells a line runs through, from one Task to the other, with a lane in each layer it skips. The
 * lines of one Task share their lanes.
 */
export function linePath(line: MapLine, layers: ReadonlyMap<number, number>): string[] {
  const keys = [taskKey(line.from)]
  for (let layer = layers.get(line.from)! + 1; layer < layers.get(line.to)!; layer++) {
    keys.push(`lane-${line.from}-${line.kind}-${layer}`)
  }
  return [...keys, taskKey(line.to)]
}

// Lanes go after the Tasks they tie with, which then start level with those in the next layer.
const LANES_LAST = 1e9

/**
 * The layers of the wide form. In the first, Tasks go by number; in each other, by the average
 * place of what leads to them in the one before, which keeps crossings few, and then by number.
 */
function wideLayers<T extends MapTask>(
  tasks: ReadonlyMap<number, T>,
  lines: readonly MapLine[],
  layers: ReadonlyMap<number, number>,
): Cell<T>[][] {
  type Placed = Cell<T> & { order: number; before: Set<string> }
  const cells = new Map<string, Placed>()
  const columns: Placed[][] = []
  const add = (key: string, layer: number, order: number, task: T | null) => {
    const cell: Placed = { key, task, order, before: new Set() }
    cells.set(key, cell)
    ;(columns[layer] ??= []).push(cell)
  }
  for (const [id, task] of tasks) add(taskKey(id), layers.get(id)!, task.number, task)
  for (const line of lines) {
    const path = linePath(line, layers)
    path.forEach((key, i) => {
      if (!cells.has(key)) add(key, layers.get(line.from)! + i, LANES_LAST + tasks.get(line.from)!.number, null)
      if (i > 0) cells.get(key)!.before.add(path[i - 1])
    })
  }
  const places = new Map<string, number>()
  return Array.from(columns, (column) => {
    const average = ({ before }: Placed) =>
      [...before].reduce((sum, key) => sum + places.get(key)!, 0) / Math.max(before.size, 1)
    const sorted = column
      .map((cell) => ({ cell, place: average(cell) }))
      .sort((a, b) => a.place - b.place || a.cell.order - b.cell.order)
    sorted.forEach(({ cell }, i) => places.set(cell.key, i))
    return sorted.map(({ cell: { key, task } }) => ({ key, task }))
  })
}

/**
 * The rows of the phone form. Each Task stands once, under the one it waits for in the deepest
 * layer, the lowest number if equal. Of those side by side, one that waits for another goes after
 * it where that can be, and otherwise they go by number.
 */
function phoneRows<T extends MapTask>(
  tasks: ReadonlyMap<number, T>,
  lines: readonly MapLine[],
  layers: ReadonlyMap<number, number>,
  byNumber: ByNumber,
): Row<T>[] {
  const before = neighbours(lines, 'to', byNumber)
  const top: number[] = []
  const under = new Map<number, number[]>()
  for (const id of tasks.keys()) {
    const waitsFor = before.get(id)
    if (!waitsFor) top.push(id)
    else {
      const holder = waitsFor.reduce((best, b) => (layers.get(b)! > layers.get(best)! ? b : best))
      under.set(holder, [...(under.get(holder) ?? []), id])
    }
  }
  const rows: Row<T>[] = []
  const place = (siblings: readonly number[], indent: number) => {
    // Each with all that stands under it, and all that those wait for.
    const left = siblings.map((id) => {
      const branch = reached(id, (at) => under.get(at) ?? [])
      return { id, branch, needs: new Set(branch.flatMap((member) => before.get(member) ?? [])) }
    })
    while (left.length > 0) {
      const ready = left.findIndex(
        (one) => !left.some((other) => other !== one && other.branch.some((id) => one.needs.has(id))),
      )
      const [{ id }] = left.splice(Math.max(ready, 0), 1)
      rows.push({ task: tasks.get(id)!, indent })
      place(under.get(id) ?? [], Math.min(indent + 1, MAX_INDENT))
    }
  }
  place(top, 0)
  return rows
}

/**
 * The Tasks in groups joined by lines: first those with something that needs you, then by how many
 * Tasks are held up in them, then by their lowest number. Nothing in it changes with time alone.
 */
export function mapGroups<T extends MapTask>(
  tasks: readonly T[],
  needsYou: ReadonlySet<number>,
): MapGroup<T>[] {
  const all = mapLines(tasks)
  const byId = new Map(tasks.map((task) => [task.id, task]))
  const byNumber = byNumberOf(tasks)
  const after = neighbours(all, 'from', byNumber)
  const before = neighbours(all, 'to', byNumber)
  const grouped = new Set<number>()
  const groups = [...byId.keys()].sort(byNumber).flatMap((start) => {
    if (grouped.has(start)) return []
    const ids = reached(start, (at) => [...(after.get(at) ?? []), ...(before.get(at) ?? [])])
    ids.sort(byNumber).forEach((id) => grouped.add(id))
    const own = new Map(ids.map((id) => [id, byId.get(id)!]))
    const lines = withoutLoops(ids, all.filter((line) => own.has(line.from)), byNumber)
    const layers = findLayers(ids, lines)
    return {
      needsYou: ids.some((id) => needsYou.has(id)),
      blocked: ids.filter((id) => own.get(id)!.blocked).length,
      group: {
        first: own.get(start)!.number,
        lines,
        layers: wideLayers(own, lines, layers),
        rows: phoneRows(own, lines, layers, byNumber),
      },
    }
  })
  return groups
    .sort(
      (a, b) =>
        Number(b.needsYou) - Number(a.needsYou) ||
        b.blocked - a.blocked ||
        a.group.first - b.group.first,
    )
    .map(({ group }) => group)
}

/** The numbers of the Tasks in a layer, without its lanes. */
export const layerTasks = (cells: readonly Cell<MapTask>[]): number[] =>
  cells.flatMap(({ task }) => (task ? [task.id] : []))

/** The numbers of the Tasks in a group. */
export const groupTasks = (group: Pick<MapGroup<MapTask>, 'rows'>): number[] =>
  group.rows.map(({ task }) => task.id)

/**
 * A key for each of these sets of Tasks, in their order, by which it is still the same one after it
 * has lost or gained a Task: that of the set `before` it shares the most Tasks with. One that shares
 * none, or whose key has gone to a closer one, gets a key not in use.
 */
export function carryKeys(
  before: ReadonlyMap<number, readonly number[]>,
  sets: readonly (readonly number[])[],
): Map<number, readonly number[]> {
  const shared = sets.flatMap((ids, i) =>
    [...before].map(([key, old]) => ({ i, key, count: ids.filter((id) => old.includes(id)).length })),
  )
  shared.sort((a, b) => b.count - a.count) // in their order if equal
  const keyOf = new Map<number, number>()
  const taken = new Set<number>()
  for (const { i, key, count } of shared) {
    if (count === 0 || keyOf.has(i) || taken.has(key)) continue
    keyOf.set(i, key)
    taken.add(key)
  }
  let unused = Math.max(-1, ...before.keys()) + 1
  return new Map(sets.map((ids, i) => [keyOf.get(i) ?? unused++, ids]))
}

/** The layer of each Task of a group, to draw its lines by. */
export function groupLayers(group: Pick<MapGroup<MapTask>, 'layers'>): Map<number, number> {
  return new Map(
    group.layers.flatMap((cells, layer) =>
      cells.flatMap(({ task }) => (task ? [[task.id, layer] as const] : [])),
    ),
  )
}

/** The groups with at least one Task that has every chosen Label, each whole, so no chain is cut. */
export function filterGroups<T extends MapTask>(
  groups: readonly MapGroup<T>[],
  chosen: readonly string[],
): MapGroup<T>[] {
  return groups.filter((group) => group.rows.some(({ task }) => matchesLabels(task, chosen)))
}

type LatestRun = {
  run_id: number
  state: RunState
  queued_for?: string | null
  held_by?: readonly HeldTask[]
}

/** What is known of a Task's work: its latest Run, and what the Desk lists of it. */
export type Work = {
  run: LatestRun | undefined
  needsYouRun: { run_id: number; state: RunState; has_questions: boolean } | undefined
  needsYouSession: { session_state: keyof typeof SESSION_LABELS } | undefined
  toReview: { run_id: number } | undefined
}

/** A Task's work, from the Runs of its Project and the Desk, which alone says what needs you. */
export function workOf(
  taskId: number,
  runs: ReadonlyMap<number, LatestRun>,
  desk: Pick<DeskData, 'needs_you' | 'to_review'>,
): Work {
  const mine = desk.needs_you.filter((item) => item.task_id === taskId)
  return {
    run: runs.get(taskId),
    needsYouRun: mine.find((item) => item.kind === 'run'),
    needsYouSession: mine.find((item) => item.kind === 'session'),
    toReview: desk.to_review.find((item) => item.task_id === taskId),
  }
}

/**
 * What to do about a Task next. A `button` opens the place to act, `text` is done from the Task's
 * panel, and a `note` says what it waits for, as nothing is yours to do.
 */
export type NextStep =
  | { form: 'button'; text: string; opens: DeskRow['opens']; needsYou: boolean }
  | { form: 'text' | 'note'; text: string }

const RUN_STEPS: Partial<Record<RunState, string>> = {
  at_gate: 'Answer its Gate',
  asking: 'Answer its questions',
  failed: 'Look at the failed Run',
  cancelled: 'Look at the cancelled Run',
}

const asSentence = (text: string) => `${text[0].toUpperCase()}${text.slice(1)}.`

/** What needs you about a Task, or null. */
function urgentStep(taskId: number, work: Work): NextStep | null {
  const { needsYouRun: run, needsYouSession: session } = work
  if (run) {
    return {
      form: 'button',
      text: RUN_STEPS[run.has_questions ? 'asking' : run.state] ?? 'Look at its Run',
      opens: { to: 'run', runId: run.run_id },
      needsYou: true,
    }
  }
  if (session) {
    return {
      form: 'button',
      text: session.session_state === 'ready' ? 'Read its Session' : 'Answer its Session',
      opens: { to: 'terminal', taskId },
      needsYou: true,
    }
  }
  return null
}

/** The next step of a Task: of a Blocked one only what needs you, as the rest is for its blockers. */
export function nextStep(
  task: Pick<MapTask, 'id' | 'blocked' | 'has_session' | 'claim' | 'child_progress'>,
  work: Work,
): NextStep | null {
  const urgent = urgentStep(task.id, work)
  if (urgent || task.blocked) return urgent
  const { run } = work
  if (run?.state === 'running' || run?.state === 'at_join' || task.has_session) {
    return { form: 'note', text: 'An Agent is working on it.' }
  }
  if (run?.state === 'queued') {
    const why = queuedShort(run.queued_for, run.held_by)
    return { form: 'note', text: why ? asSentence(why) : 'Waiting in the Queue.' }
  }
  // It waits on you, but the Desk was read before it did: nothing is said until the Desk says it.
  if (run && isUnfinished(run.state)) return null
  if (task.claim && task.claim.holder_task_id !== task.id) {
    return { form: 'note', text: `Claimed by ${namedTask(task.claim.holder_task_number)}.` }
  }
  if (work.toReview) {
    return {
      form: 'button',
      text: 'Review its Run',
      opens: { to: 'run', runId: work.toReview.run_id },
      needsYou: false,
    }
  }
  const progress = task.child_progress
  if (!progress) return { form: 'text', text: 'Next: start it' }
  if (progress.done === progress.total) return { form: 'text', text: 'Next: finish it' }
  return {
    form: 'text',
    text: `Next: finish its Child Tasks (${progress.done} of ${progress.total} done)`,
  }
}

/**
 * Whether to begin with a Task: it is not Blocked and its next step is yours. Not a Parent Task
 * whose open Child Tasks are all Blocked, as those wait for something else first.
 */
export function beginHere(
  task: Pick<MapTask, 'blocked' | 'children' | 'blocked_child_ids'>,
  step: NextStep | null,
): boolean {
  if (task.blocked || step === null || step.form === 'note') return false
  const open = task.children.filter(isOpenChild)
  return open.length === 0 || open.some((child) => !task.blocked_child_ids.includes(child.id))
}

/** A part of an item's state line, in the tone of its state where it is one. */
export type StatePart = { text: string; tone?: RowTone }

/**
 * An item's state line: its place, its Parent Task, and the states of its live Session and its
 * latest Run. A Cancelled Run is quiet unless it needs you, as on a Card.
 */
export function stateParts(
  task: Pick<MapTask, 'column' | 'parent_id' | 'parent_number' | 'has_session' | 'session_state'>,
  work: Pick<Work, 'run' | 'needsYouRun'> | null,
): StatePart[] {
  const parts: StatePart[] = [{ text: placeName(task) }]
  if (task.parent_number != null) parts.push({ text: `Under ${taskNumber(task.parent_number)}` })
  if (task.has_session) {
    const state = task.session_state
    parts.push({
      text: `Session: ${state ? SESSION_LABELS[state] : 'Running'}`,
      tone: state ? SESSION_TONES[state] : 'active',
    })
  }
  if (work?.run) {
    const { state } = work.run
    const quiet = state === 'cancelled' && !work.needsYouRun
    const tone = work.needsYouRun ? needsYouTone(state) : runTone(state)
    parts.push({ text: runListLabel(state), tone: quiet ? 'quiet' : tone })
  }
  return parts
}

/** An item of the map, in words: the same in both forms. */
export type MapItem = {
  beginHere: boolean
  state: StatePart[]
  /** `Blocked by T-12, T-14`, with every blocker not in Done; null unless it is Blocked. */
  blockedBy: string | null
  /** What else it waits for and what waits for it, a line each. */
  lines: string[]
  step: NextStep | null
  /** The tone of what needs you, for its edge; null where nothing does. */
  tone: RowTone | null
}

const listed = (numbers: readonly number[]) => numbers.map(taskNumber).join(', ')

/** What needs you, in its tone, as on the Desk; null where nothing does. */
function urgentTone(work: Work | null): RowTone | null {
  if (work?.needsYouRun) return needsYouTone(work.needsYouRun.state)
  return work?.needsYouSession ? SESSION_TONES[work.needsYouSession.session_state] : null
}

/** What an item says. Without `work`, as the Runs or the Desk can't be read, it has no next step. */
export function mapItem(
  task: MapTask,
  work: Work | null,
  context: { lines: readonly MapLine[]; heldUp: ReadonlyMap<number, number> },
): MapItem {
  const step = work && nextStep(task, work)
  const inside = context.lines
    .filter((line) => line.kind === 'child' && line.to === task.id)
    .flatMap((line) => task.children.filter((child) => child.id === line.from))
    .map((child) => child.number)
  const held = work?.run?.state === 'queued' ? (work.run.held_by ?? []) : []
  const unmerged = held.filter((h) => h.state === 'unmerged')
  // Where only merges are missing, the note of what its Run waits for has said it.
  const alreadySaid = step?.form === 'note' && unmerged.length === held.length
  const holds = context.heldUp.get(task.id) ?? 0
  const lines: string[] = []
  if (inside.length > 0) lines.push(`Waits for ${listed(inside)} inside it`)
  if (unmerged.length > 0 && !alreadySaid) {
    lines.push(`Its Run also waits for ${listed(unmerged.map((h) => h.number))} to be merged`)
  }
  if (holds > 0) lines.push(`Holds up ${holds} ${holds === 1 ? 'Task' : 'Tasks'}`)
  return {
    beginHere: beginHere(task, step),
    state: stateParts(task, work),
    blockedBy: task.blocked ? blockedByNumbers(task) : null,
    lines,
    step,
    tone: urgentTone(work),
  }
}
