/**
 * What a save answered with is written into what is cached, so that it shows at once, and the rest
 * is read again behind it: a save is over when its request is answered. Reads under way are
 * cancelled first, as they began before the save and would put the old state back. What the answer
 * doesn't tell (blockers' marks, counts of other things, what a Run did) is left to the reread.
 *
 * The counts and the order written here follow the server's rules on purpose, so that a save shows
 * at once; the reread corrects them where the two differ. The rules are those of:
 * - `read_board`, `_done_cards`, `_done_tasks`, `_column_tasks`, `_has_card_outside_now` and
 *   `_wip_target` in `board/tasks.py`, for which Cards a board has, in what order, and its counts;
 * - `TaskTree.counted_children` and `TaskTree.progress`, for a Parent Task's Child Tasks;
 * - `_release_children` and `settle_children`, for the Child Tasks of a Task deleted or finished;
 * - `unfinished_task_ids` in `workflows/occupancy.py`, for `has_unfinished_run`;
 * - `list_inbox`, for the Inbox listing Ideas newest first.
 */
import type { QueryClient, QueryKey } from '@tanstack/react-query'
import type { Idea, PromoteResult } from '../ideas/api'
import type { Run } from '../workflows/api'
import type { Board, CardTask, LiveSession, Note, SyncStatus, Task } from './api'
// The `.ts` extension lets node's test runner load this file.
import { isUnfinished } from '../workflows/runStates.ts'
import { hasCard } from './labelFilter.ts'

const BOARDS = ['board']
const COLUMNS = ['now', 'next', 'later', 'done', 'intake'] as const
type Column = (typeof COLUMNS)[number]
type Lists = Record<Column, CardTask[]>
type View = { allDone: boolean; withChildren?: boolean }

/**
 * Writes with `write` once the reads under `cancel` are dropped, then has `reread` read anew.
 * With `wait` the save is not over until they are read.
 */
export async function writeSaved(
  client: QueryClient,
  write: () => void,
  {
    cancel = [BOARDS],
    reread = [BOARDS],
    wait = false,
  }: { cancel?: QueryKey[]; reread?: QueryKey[]; wait?: boolean } = {},
) {
  await Promise.all(cancel.map((queryKey) => client.cancelQueries({ queryKey })))
  write()
  const read = reread.map((queryKey) => client.invalidateQueries({ queryKey }))
  // Else not waited for: the save is over.
  if (wait) await Promise.all(read)
}

/** Reads the boards, and all that goes with them, again, without waiting for it. */
export function rereadBoards(client: QueryClient) {
  void client.invalidateQueries({ queryKey: BOARDS })
}

/** What a request that answered with a Task had sent, as far as it matters here. */
export type Sent = {
  swap_out_task_id?: number | null
  finish_children?: 'wontfix' | null
}

/**
 * Writes a Task a save answered with. Of a Swap nothing is written: the server drops one when Now
 * has room again, and its answer doesn't say whether it did. The save then waits for the boards,
 * so that what was asked of it shows once it is over.
 */
export function saveTask(client: QueryClient, task: Task, sent?: Sent) {
  return writeSaved(
    client,
    () => {
      putTask(client, task)
      // Its own query too, read or not: the panel reads it once the board no longer lists it.
      client.setQueryData([...BOARDS, 'task', task.id], task)
      if (sent?.finish_children === 'wontfix' && task.column === 'done') finishBelow(client, task)
    },
    { wait: sent?.swap_out_task_id != null },
  )
}

/**
 * Takes a deleted Task off the boards, and with `withBelow` every Task below it. Those kept pass
 * to its Parent Task, if it has one; where they then have a Card is left to the reread.
 */
export function forgetTask(client: QueryClient, taskId: number, withBelow = false) {
  return writeSaved(client, () => {
    // As it was, for the Child Tasks it passes on.
    const gone =
      client.getQueryData<Task>([...BOARDS, 'task', taskId]) ??
      cachedBoards(client)
        .map(([, board]) => cardOn(board, taskId)?.card)
        .find((card) => card !== undefined)
    for (const [key, board] of cachedBoards(client)) {
      const found = cardOn(board, taskId)
      let lists = without(board, taskId)
      if (withBelow) {
        for (const card of COLUMNS.flatMap((column) => (lists as Lists)[column])) {
          if (card.ancestor_ids?.includes(taskId)) lists = without(lists, card.id)
        }
      }
      // A Child Task is not counted in Done, so those below change no count of it.
      const counted = found?.column === 'done' && found.card.parent_id == null
      const own = found?.card.project_id === key[1]
      client.setQueryData(
        key,
        recounted({ ...lists, done_total: board.done_total - Number(counted && own) }, board),
      )
    }
    eachTask(client, (other) => {
      let parent = withChild(other, { id: taskId, parent_id: null } as Task)
      if (withBelow) return parent
      for (const child of other.id === gone?.parent_id ? gone.children : []) {
        const children = [...parent.children, child]
        parent = withChild({ ...parent, children }, { ...child, parent_id: parent.id })
      }
      return withoutAbove(parent, taskId)
    })
  })
}

/** `task` with the deleted Task `gone` no longer above it. */
function withoutAbove(task: CardTask, gone: number): CardTask {
  const at = task.ancestor_ids?.indexOf(gone) ?? -1
  if (at < 0) return task
  const rest = <T>(list: T[]) => list.filter((_, index) => index !== at)
  const ancestors = rest(task.ancestors)
  const next = {
    ...task,
    ancestors,
    ancestor_ids: rest(task.ancestor_ids),
    ancestor_numbers: rest(task.ancestor_numbers),
  }
  if (task.parent_id !== gone) return next
  const parent = ancestors.at(-1)
  return {
    ...next,
    parent_id: parent?.id ?? null,
    parent_number: parent?.number ?? null,
    parent_title: parent?.title ?? null,
  }
}

/**
 * Every open Task below `parent` was finished with it, as `wontfix`, save those waiting in Intake
 * under a Task that isn't there.
 */
function finishBelow(client: QueryClient, parent: Task) {
  const open = new Map<number, CardTask>()
  for (const [, board] of cachedBoards(client)) {
    for (const card of COLUMNS.flatMap((column) => (board as Lists)[column])) {
      const waits = [...(card.ancestors ?? []), card].some((one) => one.column === 'intake')
      if (card.ancestor_ids?.includes(parent.id) && card.column !== 'done' && !waits) {
        open.set(card.id, card)
      }
    }
  }
  for (const card of open.values()) {
    putTask(client, { ...card, column: 'done', finished_at: parent.finished_at })
  }
}

/**
 * Marks the Task of each Run a request answered with as having an unfinished Run, or not, so that
 * no Run is offered for one that has just begun. A Run that ended with a Track change is left to
 * the reread: another began after it.
 */
export function markRuns(client: QueryClient, runs: Pick<Run, 'task_id' | 'state' | 'follow_on'>[]) {
  const marks = new Map<number, boolean>()
  for (const run of runs) {
    const unfinished = isUnfinished(run.state)
    if (unfinished || !run.follow_on) marks.set(run.task_id, unfinished)
  }
  if (marks.size === 0) return
  eachTask(client, (task) => {
    const mark = marks.get(task.id)
    return mark === undefined || task.has_unfinished_run === mark
      ? task
      : { ...task, has_unfinished_run: mark }
  })
}

/** Writes how the latest Sync went into the Project's boards. */
export function saveSyncStatus(client: QueryClient, projectId: number, status: SyncStatus) {
  return writeSaved(client, () => {
    for (const [key, board] of cachedBoards(client)) {
      if (key[1] === projectId) client.setQueryData(key, { ...board, sync_status: status })
    }
  })
}

/** Writes a new, edited or marked Note into the Notes read so far. */
export function saveNote(client: QueryClient, note: Note) {
  return writeSaved(client, () =>
    client.setQueriesData<Note[]>({ queryKey: [...BOARDS, 'notes'] }, (notes) => {
      if (!notes) return notes
      const others = notes.map((other) => (other.id === note.id ? note : withMark(other, note)))
      const taskId = notes[0]?.task_id
      const added = !notes.some((other) => other.id === note.id) && taskId === note.task_id
      return added ? [...others, note] : others
    }),
  )
}

/** Takes a deleted Note out. The Notes it superseded are current again. */
export function forgetNote(client: QueryClient, noteId: number) {
  return writeSaved(client, () =>
    client.setQueriesData<Note[]>({ queryKey: [...BOARDS, 'notes'] }, (notes) =>
      notes
        ?.filter((note) => note.id !== noteId)
        .map((note) => ({
          ...note,
          superseded: note.superseded?.note_id === noteId ? null : note.superseded,
          supersedes: note.supersedes.filter((ref) => ref.note_id !== noteId),
        })),
    ),
  )
}

/**
 * Writes an Idea into the Inbox's lists, each under what it is filtered by, newest first; one no
 * longer open leaves them. The Tasks a promotion made go onto the boards.
 */
export function saveIdea(client: QueryClient, idea: Idea, made: PromoteResult['tasks'] = []) {
  const everything = { cancel: [BOARDS, ['ideas']], reread: [BOARDS, ['ideas']] }
  return writeSaved(
    client,
    () => {
      for (const [key, ideas] of client.getQueriesData<Idea[]>({ queryKey: ['ideas'] })) {
        if (!ideas) continue
        const filter = key[1]
        const listed =
          idea.state === 'open' &&
          (filter === 'all' || (filter === 'none' ? null : filter) === idea.project_id)
        const others = ideas.filter((other) => other.id !== idea.id)
        if (listed) {
          const older = others.findIndex(
            (other) => Date.parse(other.created_at) < Date.parse(idea.created_at),
          )
          others.splice(older < 0 ? others.length : older, 0, idea)
        }
        client.setQueryData(key, others)
      }
      made.forEach((task) => putTask(client, task))
    },
    everything,
  )
}

/** `other` with the list of what it superseded, as `note` now says. */
function withMark(other: Note, note: Note): Note {
  const supersedes = other.supersedes.filter((ref) => ref.note_id !== note.id)
  if (note.superseded?.note_id === other.id) {
    supersedes.push({ note_id: note.id, task_id: note.task_id, task_number: note.task_number })
    supersedes.sort((a, b) => a.note_id - b.note_id)
  }
  return { ...other, supersedes }
}

/** Every board cached with something in it, whichever Project and view. */
function cachedBoards(client: QueryClient): [readonly [string, number, View], Board][] {
  return client
    .getQueriesData<Board>({
      queryKey: BOARDS,
      predicate: ({ queryKey }) => queryKey.length === 3 && typeof queryKey[1] === 'number',
    })
    .filter((entry) => entry[1] !== undefined) as [readonly [string, number, View], Board][]
}

function cardOn(board: Board, taskId: number) {
  for (const column of COLUMNS) {
    const card = (board as Lists)[column].find((one) => one.id === taskId)
    if (card) return { column, card }
  }
}

function without(board: Board, taskId: number): Board {
  const next = { ...board } as Board & Lists
  for (const column of COLUMNS) {
    const list = (board as Lists)[column]
    if (list.some((card) => card.id === taskId)) {
      next[column] = list.filter((card) => card.id !== taskId) as Board['now']
    }
  }
  return next
}

/** With the WIP count of the Now strip it now has. */
function recounted(board: Board, before: Board): Board {
  const count = board.now.length
  if (count === before.now.length) return board
  return { ...board, wip: { ...board.wip, count, over_target: count > board.wip.target } }
}

/** Puts the Task where it now belongs on a board, once, or nowhere. */
function placed(board: Board, projectId: number, view: View, task: CardTask): Board {
  const found = cardOn(board, task.id)
  const column = task.column as Column
  const here =
    column === 'now' ||
    (task.project_id === projectId && (view.withChildren === true || hasCard(task)))
  const card = { ...found?.card, ...task }
  if (column !== 'now') delete card.project_name
  let next = board as Board & Lists
  // Where it was, if it was and its place hasn't changed: a filtered view counts otherwise.
  const stays =
    here &&
    found?.column === column &&
    (column === 'done' || found.card.position === task.position)
  if (stays) {
    next = { ...next, [column]: next[column].map((one) => (one.id === task.id ? card : one)) }
  } else {
    next = without(board, task.id) as Board & Lists
    if (here) next = { ...next, [column]: inserted(next[column], card, column, view, board) }
  }
  if (task.project_id === projectId) {
    const counts = (one: CardTask) => one.column === 'done' && one.parent_id == null
    // A Task the board doesn't show may or may not have been counted: only a new one is known
    // not to have been, and that is left to the reread.
    const delta = found ? Number(counts(card)) - Number(counts(found.card)) : 0
    if (delta) next = { ...next, done_total: board.done_total + delta }
  }
  return recounted(next, board)
}

function inserted(
  list: CardTask[],
  card: CardTask,
  column: Column,
  view: View,
  board: Board,
): CardTask[] {
  const cards = [...list]
  if (column === 'done') {
    // Newest finish first, and only as many Cards as the view gives.
    const finished = (one: CardTask) => Date.parse(one.finished_at ?? '') || 0
    const at = cards.findIndex((one) => finished(one) <= finished(card))
    cards.splice(at < 0 ? cards.length : at, 0, card)
    let shown = 0
    return view.allDone
      ? cards
      : cards.filter((one) => one.parent_id != null || ++shown <= board.done_limit)
  }
  // Its position counts the Cards, and not what a filtered view has besides. Now's are all Cards.
  let seen = 0
  const at = cards.findIndex((one) => hasCard(one) && seen++ === card.position)
  cards.splice(at < 0 ? cards.length : at, 0, card)
  return cards
}

/** Writes the Task into every board and every Task read by itself. */
function putTask(client: QueryClient, task: Task) {
  const boards = cachedBoards(client)
  const now = boards.flatMap(([, board]) => board.now)
  const projects = client.getQueryData<{ id: number; name: string }[]>(['projects'])
  const name =
    projects?.find((project) => project.id === task.project_id)?.name ??
    now.find((card) => card.project_id === task.project_id)?.project_name
  const card: CardTask = task.column === 'now' ? { ...task, project_name: name } : task
  for (const [key, board] of boards) {
    client.setQueryData(key, placed(board, key[1], key[2], card))
  }
  eachTask(client, (other) =>
    other.id === task.id ? { ...other, ...task } : withChild(other, task),
  )
  // Only the live ones are listed.
  if (task.has_session === false) {
    client.setQueryData<{ list: LiveSession[] | null }>([...BOARDS, 'sessions'], (sessions) =>
      sessions?.list?.some((one) => one.task_id === task.id)
        ? { ...sessions, list: sessions.list.filter((one) => one.task_id !== task.id) }
        : sessions,
    )
  }
}

/** Changes every Task cached: the Cards of the boards, and those read by themselves. */
function eachTask(client: QueryClient, change: (task: CardTask) => CardTask) {
  for (const [key, board] of cachedBoards(client)) {
    const next = { ...board } as Board & Lists
    for (const column of COLUMNS) {
      const list = (board as Lists)[column]
      const changed = list.map(change)
      if (changed.some((card, at) => card !== list[at])) next[column] = changed as Board['now']
    }
    client.setQueryData(key, next)
  }
  client.setQueriesData<Task>(
    {
      queryKey: BOARDS,
      // Not the publish preview, which is under a Task's key and is none.
      predicate: ({ queryKey }) =>
        (queryKey[1] === 'task' && queryKey.length === 3) || queryKey[1] === 'task-number',
    },
    (task) => task && change(task),
  )
}

/** `parent` with `task` among its Child Tasks, or not, as the Task now says. */
function withChild(
  parent: CardTask,
  task: Pick<Task, 'id' | 'number' | 'title' | 'column' | 'parent_id' | 'take_on'>,
): CardTask {
  const listed = parent.children?.find((child) => child.id === task.id)
  const belongs = task.parent_id === parent.id
  if (!listed && !belongs) return parent
  let children = parent.children.filter((child) => child.id !== task.id)
  if (belongs) {
    const { id, number, title, column, take_on } = task
    children.push({
      ...(listed ?? { latest_run_state: null }),
      ...{ id, number, title, column },
      ...(take_on && { take_on }),
    })
    children = children.sort((a, b) => a.id - b.id)
  }
  // One in Intake counts only for a Parent Task that is there itself (ADR-0082).
  const inIntake = [...parent.ancestors, parent].some((one) => one.column === 'intake')
  const counted = children.filter((child) => inIntake || child.column !== 'intake')
  return {
    ...parent,
    children,
    child_progress: counted.length
      ? { done: counted.filter((child) => child.column === 'done').length, total: counted.length }
      : null,
    blocked_child_ids: parent.blocked_child_ids.filter((id) => belongs || id !== task.id),
  }
}
