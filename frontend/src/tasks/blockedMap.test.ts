import assert from 'node:assert/strict'
import { test } from 'node:test'
import {
  MAX_INDENT,
  beginHere,
  carryKeys,
  filterGroups,
  groupLayers,
  groupTasks,
  heldUp,
  layerTasks,
  linePath,
  mapGroups,
  mapItem,
  mapLines,
  mapTasks,
  nextStep,
  stateParts,
  workOf,
  type MapGroup,
  type MapTask,
  type Work,
} from './blockedMap.ts'
import type { BoardColumnName, ColumnName } from './api'
import type { RunState } from '../workflows/runStates.ts'

type Extra = Partial<Omit<MapTask, 'labels' | 'blocked_by'>> & { labels?: string[]; by?: number[] }

const blockerRead = (id: number, column: ColumnName = 'later') => ({
  id,
  number: id,
  title: `Task ${id}`,
  column,
  wontfix: false,
  in_intake: false,
})

/** A Task Blocked by the open Tasks in `by`. */
function task(id: number, { by = [], labels = [], ...extra }: Extra = {}): MapTask {
  return {
    id,
    number: id,
    project_id: 1,
    title: `Task ${id}`,
    column: 'later',
    parent_id: null,
    labels: labels.map((name) => ({ name })) as MapTask['labels'],
    blocked: by.length > 0,
    blocked_by: by.map((b) => blockerRead(b)),
    blocked_child_ids: [],
    children: [],
    child_progress: null,
    claim: null,
    has_session: false,
    session_state: null,
    ...extra,
  }
}

function board(tasks: MapTask[]): Record<BoardColumnName, MapTask[]> {
  const of = (column: BoardColumnName) => tasks.filter((t) => t.column === column)
  return { now: of('now'), next: of('next'), later: of('later'), done: of('done') }
}

const ids = (tasks: MapTask[]) => tasks.map((t) => t.id)
const groupsOf = (tasks: MapTask[], needsYou: number[] = []) =>
  mapGroups(mapTasks(board(tasks), 1), new Set(needsYou))
const layersOf = (group: MapGroup<MapTask>) =>
  group.layers.map((cells) => cells.map((cell) => cell.task?.id ?? 'lane'))
const rowsOf = (group: MapGroup<MapTask>) => group.rows.map((r) => [r.task.id, r.indent])

const IDLE: Work = {
  run: undefined,
  needsYouRun: undefined,
  needsYouSession: undefined,
  toReview: undefined,
}
const inRun = (state: RunState, more: object = {}): Work => ({
  ...IDLE,
  run: { run_id: 7, state, ...more },
})
const runNeedsYou = (state: RunState): Work => ({
  ...inRun(state),
  needsYouRun: { run_id: 7, state, has_questions: state === 'asking' },
})

test('the map has each Blocked Task and its open blockers, once', () => {
  const tasks = [
    task(1, { column: 'now' }),
    task(2, { by: [1] }),
    task(3, { by: [1, 2], parent_id: 8, parent_number: 8 }),
    task(4), // free, and blocks nothing
    task(5, { column: 'done', by: [1] }), // Blocked, but finished
    task(6, { column: 'now', by: [1], project_id: 2 }), // Now holds other Projects' Tasks too
    { ...task(7, { by: [1] }), blocked_by: [blockerRead(1), blockerRead(9, 'done')] },
    task(9, { column: 'done' }),
  ]
  assert.deepEqual(ids(mapTasks(board(tasks), 1)), [1, 2, 3, 7])
  assert.deepEqual(mapTasks(board([task(4), task(9, { column: 'done' })]), 1), [])
})

test('the map leaves out Tasks in Intake, a Child Task inside a Parent Task there too', () => {
  const inside = {
    ...task(3, { by: [1] }),
    ancestors: [{ column: 'intake' }],
  }
  // Task 4 waits, on the Board, for one in Intake, which the board's Columns don't hold.
  const tasks = [task(1), inside, task(4, { by: [9] })]

  assert.deepEqual(ids(mapTasks(board(tasks), 1)), [4])
})

test('an empty Project has no groups', () => {
  assert.deepEqual(groupsOf([]), [])
})

test('a diamond has three layers, and its last Task stands once', () => {
  const groups = groupsOf([
    task(1),
    task(2, { by: [1] }),
    task(3, { by: [1] }),
    task(4, { by: [2, 3] }),
  ])
  assert.equal(groups.length, 1)
  assert.deepEqual(layersOf(groups[0]), [[1], [2, 3], [4]])
  // Under 2, the lower of two in one layer, which then goes after 3: blockers come first.
  assert.deepEqual(rowsOf(groups[0]), [
    [1, 0],
    [3, 1],
    [2, 1],
    [4, 2],
  ])
  assert.equal(groups[0].lines.length, 4)
})

test('a Task is held up once, however many ways lead to it', () => {
  const tasks = [task(1), task(2, { by: [1] }), task(3, { by: [1] }), task(4, { by: [2, 3] })]
  assert.deepEqual(
    [...heldUp(tasks, mapLines(tasks))],
    [
      [1, 3],
      [2, 1],
      [3, 1],
      [4, 0],
    ],
  )
})

test('a line that skips a layer has a lane of its own there', () => {
  const [group] = groupsOf([task(1), task(2, { by: [1] }), task(3, { by: [1, 2] })])
  assert.deepEqual(layersOf(group), [[1], [2, 'lane'], [3]])
  const skipping = group.lines.find((line) => line.from === 1 && line.to === 3)!
  assert.deepEqual(linePath(skipping, groupLayers(group)), [
    'task-1',
    group.layers[1][1].key,
    'task-3',
  ])
})

test('in a layer, Tasks follow the order of their blockers', () => {
  const [group] = groupsOf([
    task(1),
    task(2),
    task(3, { by: [2] }),
    task(4, { by: [1] }),
    task(5, { by: [3, 4] }),
  ])
  assert.deepEqual(layersOf(group), [[1, 2], [4, 3], [5]])
})

test('groups: what needs you first, then the most held up, then the lowest number', () => {
  const tasks = [
    task(1),
    task(2, { by: [1] }),
    task(3),
    task(4, { by: [3] }),
    task(5),
    task(6, { by: [5] }),
    task(7, { by: [5] }),
  ]
  const keys = (needsYou: number[]) => groupsOf(tasks, needsYou).map((group) => group.first)
  assert.deepEqual(keys([]), [5, 1, 3])
  assert.deepEqual(keys([4]), [3, 5, 1])
})

test('finishing the lowest Task of a group keeps the group and the layers that are left', () => {
  const keys = (carried: ReadonlyMap<number, unknown>) => [...carried.keys()]
  const other = [task(1), task(2, { by: [1] })]
  const before = groupsOf([
    ...other,
    task(7),
    task(8, { by: [7] }),
    task(9, { by: [7] }),
    task(10, { by: [8, 9] }),
  ])
  const after = groupsOf([...other, task(8), task(9), task(10, { by: [8, 9] })])
  const groups = carryKeys(new Map(), before.map(groupTasks))
  assert.deepEqual(keys(groups), [0, 1])
  assert.deepEqual(after.map((group) => group.first), [1, 8])
  assert.deepEqual(keys(carryKeys(groups, after.map(groupTasks))), [1, 0])
  const layers = carryKeys(new Map(), before[0].layers.map(layerTasks))
  assert.deepEqual(keys(layers), [0, 1, 2])
  assert.deepEqual(keys(carryKeys(layers, after[1].layers.map(layerTasks))), [1, 2])
})

test('a group that splits or is new gets a key of its own', () => {
  const before = new Map([
    [4, [1, 2, 3, 5]],
    [6, [8, 9]],
  ])
  const keys = (...sets: number[][]) => [...carryKeys(before, sets).keys()]
  assert.deepEqual(keys([1], [2, 3, 5]), [7, 4])
  assert.deepEqual(keys([8, 9, 1, 2, 3]), [4])
  assert.deepEqual(keys([20, 21], [9, 8]), [7, 6])
})

test('a Parent Task waits for a Blocked Child Task that is on the map', () => {
  const tasks = [
    task(1),
    task(2, { by: [1], parent_id: 3, parent_number: 3 }),
    task(3, { children: [{ id: 2, number: 2, title: '', column: 'later', latest_run_state: null }], blocked_child_ids: [2] }),
    task(4, { by: [3] }),
  ]
  const [group] = groupsOf(tasks)
  assert.deepEqual(layersOf(group), [[1], [2], [3], [4]])
  assert.deepEqual(
    group.lines.filter((line) => line.kind === 'child'),
    [{ from: 2, to: 3, kind: 'child' }],
  )
  const context = { lines: group.lines, heldUp: heldUp(tasks, group.lines) }
  assert.deepEqual(mapItem(tasks[2], IDLE, context).lines, [
    'Waits for T-2 inside it',
    'Holds up 1 Task',
  ])
  // Through its Parent Task, the Child Task holds up what that blocks.
  assert.equal(context.heldUp.get(2), 1)
  assert.equal(context.heldUp.get(1), 2)
})

test('a loop ends, with every Task on the map and no line going back', () => {
  const tasks = [
    task(1, { by: [3] }),
    task(2, { by: [1] }),
    task(3, { by: [2] }),
    task(4, { by: [4] }),
  ]
  const groups = groupsOf(tasks)
  assert.deepEqual(groups.map(layersOf), [[[1], [2], [3]], [[4]]])
  assert.deepEqual(groups.map((group) => group.rows.length), [3, 1])
  assert.deepEqual(groups[0].lines.map((line) => [line.from, line.to]), [[1, 2], [2, 3]])
  assert.equal(heldUp(tasks, mapLines(tasks)).get(1), 2)
})

test('the phone form indents three levels at most', () => {
  const [group] = groupsOf(
    Array.from({ length: 8 }, (_, i) => task(i + 1, { by: i > 0 ? [i] : [] })),
  )
  assert.equal(group.layers.length, 8)
  assert.deepEqual(group.rows.map((r) => r.indent), [0, 1, 2, 3, 3, 3, 3, 3])
  assert.equal(MAX_INDENT, 3)
})

test('a Task with several blockers stands under the one in the deepest layer', () => {
  const [group] = groupsOf([task(1), task(2), task(3, { by: [2] }), task(4, { by: [1, 3] })])
  assert.deepEqual(rowsOf(group), [
    [1, 0],
    [2, 0],
    [3, 1],
    [4, 2],
  ])
})

test('40 Tasks are each there once, in both forms', () => {
  const many = Array.from({ length: 40 }, (_, i) =>
    task(i + 1, { by: [i - 2, i - 6, i - 10].filter((b) => b > 0) }),
  )
  const groups = groupsOf(many)
  const sorted = (found: number[]) => found.sort((a, b) => a - b)
  assert.deepEqual(sorted(groups.flatMap((g) => g.rows.map((r) => r.task.id))), ids(many))
  assert.deepEqual(sorted(groups.flatMap((g) => [...groupLayers(g).keys()])), ids(many))
})

test('a filter keeps whole groups with a Task that has every Label', () => {
  const groups = groupsOf([
    task(1, { labels: ['bug', 'api'] }),
    task(2, { by: [1], labels: ['docs'] }),
    task(3, { labels: ['bug'] }),
    task(4, { by: [3], labels: ['api'] }),
  ])
  const kept = (...chosen: string[]) => filterGroups(groups, chosen).map((g) => g.first)
  assert.deepEqual(kept('Bug', 'api'), [1])
  assert.equal(filterGroups(groups, ['docs'])[0].rows.length, 2)
  assert.deepEqual(kept('other'), [])
  assert.deepEqual(kept(), [1, 3])
})

test('the next step: each row of the table, and where it opens', () => {
  const button = (text: string, opens: object, needsYou = true) => ({
    form: 'button',
    text,
    opens,
    needsYou,
  })
  const note = (text: string) => ({ form: 'note', text })
  const words = (text: string) => ({ form: 'text', text })
  const run = { to: 'run', runId: 7 }
  const terminal = { to: 'terminal', taskId: 1 }
  const free = task(1)
  const session = (session_state: 'needs_input' | 'ready'): Work => ({
    ...IDLE,
    needsYouSession: { session_state },
  })
  const parent = (done: number, total: number) => task(1, { child_progress: { done, total } })
  const claimed = (by: number) => task(1, { claim: { holder_task_id: by, holder_task_number: by, holder_title: 'x' } })
  const cases: [string, MapTask, Work, object][] = [
    ['At a Gate', free, runNeedsYou('at_gate'), button('Answer its Gate', run)],
    ['Asking', free, runNeedsYou('asking'), button('Answer its questions', run)],
    ['Failed', free, runNeedsYou('failed'), button('Look at the failed Run', run)],
    ['Cancelled', free, runNeedsYou('cancelled'), button('Look at the cancelled Run', run)],
    ['Needs input', free, session('needs_input'), button('Answer its Session', terminal)],
    ['Ready', free, session('ready'), button('Read its Session', terminal)],
    ['Running', free, inRun('running'), note('An Agent is working on it.')],
    ['At a Join', free, inRun('at_join'), note('An Agent is working on it.')],
    ['live', task(1, { has_session: true }), IDLE, note('An Agent is working on it.')],
    ['Queued', free, inRun('queued', { queued_for: 'cap' }), note('Waiting for a free place.')],
    ['Queued, no reason', free, inRun('queued'), note('Waiting in the Queue.')],
    ['Claimed', claimed(9), IDLE, note('Claimed by T-9.')],
    ['its own Claim', claimed(1), IDLE, words('Next: start it')],
    [
      'To review',
      free,
      { ...inRun('completed'), toReview: { run_id: 7 } },
      button('Review its Run', run, false),
    ],
    ['Child Tasks open', parent(3, 5), IDLE, words('Next: finish its Child Tasks (3 of 5 done)')],
    ['Child Tasks done', parent(5, 5), IDLE, words('Next: finish it')],
    ['anything else', free, IDLE, words('Next: start it')],
    ['Cancelled by you', free, inRun('cancelled'), words('Next: start it')],
  ]
  for (const [name, about, work, expected] of cases) {
    assert.deepEqual(nextStep(about, work), expected, name)
  }
})

test('a Blocked Task has a next step only if it needs you', () => {
  const blocked = task(2, { by: [1] })
  assert.equal(nextStep(blocked, IDLE), null)
  assert.equal(nextStep(blocked, { ...inRun('completed'), toReview: { run_id: 7 } }), null)
  assert.equal(nextStep(blocked, runNeedsYou('failed'))?.text, 'Look at the failed Run')
})

test('a Run that waits on you is not said to be startable before the Desk lists it', () => {
  assert.equal(nextStep(task(1), inRun('at_gate')), null)
})

test('Begin here is on a free Task whose next step is yours', () => {
  const says = (about: MapTask, work = IDLE) => beginHere(about, nextStep(about, work))
  // A Child Task in Intake is not an open one, so Blocked ones are all that are open here.
  const waiting = task(1, {
    children: [
      { id: 2, number: 2, title: '', column: 'later', latest_run_state: null },
      { id: 3, number: 3, title: '', column: 'intake', latest_run_state: null },
    ],
    blocked_child_ids: [2],
  })
  assert.equal(says(waiting), false)
  assert.equal(says(task(1)), true)
  assert.equal(says(task(1), runNeedsYou('at_gate')), true)
  assert.equal(says(task(1), inRun('running')), false)
  assert.equal(says(task(2, { by: [1] }), runNeedsYou('at_gate')), false)
  const parent = (blocked_child_ids: number[]) =>
    task(1, {
      children: [2, 3].map((id) => ({ id, number: id, title: '', column: 'later', latest_run_state: null })),
      child_progress: { done: 0, total: 2 },
      blocked_child_ids,
    })
  assert.equal(says(parent([2])), true)
  assert.equal(says(parent([2, 3])), false)
})

test('what needs you is what the Desk lists of the Task', () => {
  const desk = {
    needs_you: [
      { kind: 'run', task_id: 1, run_id: 7, state: 'failed', has_questions: false },
      { kind: 'session', task_id: 2, session_state: 'ready' },
    ],
    to_review: [{ task_id: 3, run_id: 8 }],
  } as unknown as Parameters<typeof workOf>[2]
  const work = (id: number) => workOf(id, new Map([[1, { run_id: 7, state: 'failed' }]]), desk)
  assert.equal(work(1).needsYouRun?.run_id, 7)
  assert.equal(work(2).needsYouSession?.session_state, 'ready')
  assert.equal(work(3).toReview?.run_id, 8)
  assert.deepEqual(work(4), IDLE)
})

test('an item names every open blocker, and only what needs you colours its edge', () => {
  const tasks = [task(1), task(2), task(3, { by: [1, 2] })]
  const lines = mapLines(tasks)
  const context = { lines, heldUp: heldUp(tasks, lines) }
  assert.equal(mapItem(tasks[2], IDLE, context).blockedBy, 'Blocked by T-1, T-2')
  assert.equal(mapItem(tasks[2], IDLE, context).tone, null)
  assert.equal(mapItem(tasks[2], runNeedsYou('failed'), context).tone, 'failed')
  assert.equal(mapItem(tasks[0], runNeedsYou('asking'), context).tone, 'gate')
  assert.equal(mapItem(tasks[0], inRun('cancelled'), context).tone, null)
})

test('an unmerged blocker is named, unless the next step has said it', () => {
  const unmerged = { id: 12, number: 12, title: 'Schema', state: 'unmerged' }
  const held = (...held_by: object[]) => inRun('queued', { queued_for: 'task_blocked', held_by })
  const context = { lines: [], heldUp: new Map() }
  const both = held({ id: 1, title: '', state: 'open' }, unmerged)
  assert.deepEqual(mapItem(task(2, { by: [1] }), both, context).lines, [
    'Its Run also waits for T-12 to be merged',
  ])
  const free = mapItem(task(2), held(unmerged), context)
  assert.deepEqual(free.lines, [])
  assert.equal(free.step?.text, 'Waiting for T-12 to be merged.')
})

test('without the Runs or the Desk there is no next step, and nothing to begin with', () => {
  const item = mapItem(task(1), null, { lines: [], heldUp: new Map([[1, 2]]) })
  assert.equal(item.step, null)
  assert.equal(item.beginHere, false)
  assert.deepEqual(item.lines, ['Holds up 2 Tasks'])
})

test('the state line: place, Parent Task, Session and Run', () => {
  assert.deepEqual(stateParts(task(1), IDLE), [{ text: 'Later' }])
  const child = task(1, { parent_id: 9, parent_number: 9, has_session: true, session_state: 'needs_input' })
  assert.deepEqual(stateParts(child, inRun('completed')), [
    { text: 'Open' },
    { text: 'Under T-9' },
    { text: 'Session: Needs input', tone: 'gate' },
    { text: 'Completed', tone: 'done' },
  ])
  const last = (work: Work) => stateParts(task(1), work).at(-1)
  assert.deepEqual(last(inRun('cancelled')), { text: 'Cancelled', tone: 'quiet' })
  assert.deepEqual(last(runNeedsYou('cancelled')), { text: 'Cancelled', tone: 'failed' })
  assert.deepEqual(last(runNeedsYou('asking')), { text: 'Has questions', tone: 'gate' })
})

test('a Completed Run the Desk lists as needing you is toned as waiting on you, not as finished', () => {
  const item = mapItem(task(1), runNeedsYou('completed'), { lines: [], heldUp: new Map() })
  assert.equal(item.tone, 'gate')
  assert.equal(item.state.at(-1)?.tone, 'gate')
})
