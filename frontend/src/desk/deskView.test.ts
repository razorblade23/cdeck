import assert from 'node:assert/strict'
import { test } from 'node:test'
import {
  childrenSummary,
  deskNavCount,
  deskRows,
  selectableRows,
  selectionAfterCollapse,
  filterByProject,
  filterDesk,
  intakeRows,
  inProgressRows,
  queuedRows,
  rowsContainOpenRun,
  selectionAfterSectionFold,
  activityKind,
  opensRun,
  type ChildRunItem,
  type InProgressRun,
  type NeedsYouItem,
  type NeedsYouRun,
  toReviewRows,
  type ToReviewRun,
} from './deskView.ts'

const run = (run_id: number, over: Partial<NeedsYouRun> = {}): NeedsYouItem => ({
  kind: 'run',
  project_id: 1,
  project_name: 'Mine',
  task_id: run_id * 10, task_number: run_id * 10,
  task_title: `Task ${run_id}`,
  run_id,
  state: 'at_gate',
  track: 'small',
  step_key: 'plan',
  has_questions: false,
  children: [],
  track_from: null,
  track_to: null,
  parent_run_id: null,
  parent_task_title: null,
  ...over,
})
const session = (task_id: number, project_id = 1): NeedsYouItem => ({
  kind: 'session',
  project_id,
  project_name: 'Mine',
  task_id,
  task_number: task_id,
  task_title: `Task ${task_id}`,
  session_state: 'needs_input',
})

test('the nav item has no count at zero or before the Desk is read', () => {
  assert.equal(deskNavCount([]), null)
  assert.equal(deskNavCount(undefined), null)
})

test('the nav item counts every item, and says so for a screen reader', () => {
  assert.deepEqual(deskNavCount([run(1)]), { text: '1', label: '1 item needs you' })
  assert.deepEqual(deskNavCount([run(1), session(2)]), { text: '2', label: '2 items need you' })
})

test('with no Project chosen every item is shown, else only that Project', () => {
  const items = [run(1), run(2, { project_id: 2 }), session(3, 2)]
  assert.equal(filterByProject(items, null).length, 3)
  assert.deepEqual(
    filterByProject(items, 2).map((item) => item.task_id),
    [20, 3],
  )
  assert.deepEqual(filterByProject(items, 9), [])
})

test('a Run row names its Task, Project, state, Track and Step, and opens its Run page', () => {
  const [row] = deskRows([run(7, { state: 'failed' })])
  assert.deepEqual(row, {
    key: 'needs-you-run-7',
    taskId: 70,
    taskNumber: 70,
    taskTitle: 'Task 7',
    projectId: 1,
    projectName: 'Mine',
    stateLabel: 'Failed',
    tone: 'failed',
    details: ['small Track', 'Step plan'],
    opens: { to: 'run', runId: 7 },
    children: [],
    childrenToggle: null,
    activity: null,
    waiting: null,
  })
})

test('an Asking Run says it has questions', () => {
  const [row] = deskRows([run(1, { state: 'asking', has_questions: true })])
  assert.equal(row.stateLabel, 'Has questions')
})

test('a Run whose has_questions is set reads Has questions whatever its state', () => {
  const [row] = deskRows([run(1, { state: 'at_gate', has_questions: true })])
  assert.equal(row.stateLabel, 'Has questions')
})

test('an escalate up item shows the Track it leaves and the one it moves to', () => {
  const [row] = deskRows([run(1, { track: 'trivial', track_from: 'trivial', track_to: 'large' })])
  assert.deepEqual(row.details, ['trivial → large Track', 'Step plan'])
  const [fresh] = deskRows([run(2, { track_from: null, track_to: 'small' })])
  assert.ok(fresh.details.includes('untriaged → small Track'))
})

test('a Parent Run that needs you nests its Child Runs', () => {
  const [row] = deskRows([
    run(1, {
      children: [{ run_id: 2, task_id: 20, task_number: 20, task_title: 'Sub', state: 'failed', step_key: 'build', queued_for: null }],
    }),
  ])
  assert.deepEqual(row.children, [
    {
      key: 'needs-you-run-1/run-2',
      taskId: 20,
      taskNumber: 20,
      taskTitle: 'Sub',
      projectId: 1,
      stateLabel: 'Failed',
      tone: 'failed',
      details: ['Step build'],
      opens: { to: 'run', runId: 2 },
      waiting: null,
    },
  ])
})

test('a Queued row with no Step yet still says what it waits for', () => {
  const [row] = queuedRows([progress(1, { state: 'queued', step_key: null, queued_for: 'blocker' })])
  assert.equal(row.waiting, 'waiting for the Child Run it builds on')
})

test('a Run listed in two sections, and a Child Run nested and alone, have a key in each', () => {
  const child = { run_id: 2, task_id: 20, task_number: 20, task_title: 'Sub', state: 'failed' as const, step_key: 'build', queued_for: null }
  const sections = [
    deskRows([run(1, { state: 'failed', children: [child] }), run(2, { state: 'failed' })]),
    inProgressRows([progress(1, { state: 'at_join', children: [child] })]),
    toReviewRows([review(3)]),
  ]
  // Run 1 twice with its toggle, Run 2 and Run 3; then also its Child Run twice.
  for (const [expanded, stops] of [[new Set<number>(), 6], [new Set([1]), 8]] as const) {
    const keys = selectableRows(sections, expanded).map((row) => row.key)
    assert.equal(keys.length, stops)
    assert.equal(new Set(keys).size, keys.length)
  }
})

test('the selection stops at a Parent, its toggle, and its Child Runs only while it is expanded', () => {
  const sections = [
    inProgressRows([
      progress(1, { children: [child(2), child(3)] }),
      progress(4, { children: [child(5)] }),
      progress(6),
    ]),
  ]
  const stops = (expanded: number[]) =>
    selectableRows(sections, new Set(expanded)).map((stop) =>
      'opens' in stop ? stop.opens : { toggles: stop.togglesChildrenOf },
    )
  const opens = (runId: number) => ({ to: 'run', runId })
  assert.deepEqual(stops([]), [opens(1), { toggles: 1 }, opens(4), { toggles: 4 }, opens(6)])
  assert.deepEqual(stops([4]), [
    opens(1),
    { toggles: 1 },
    opens(4),
    { toggles: 4 },
    opens(5),
    opens(6),
  ])
})

test('hiding the selected Child Run moves the selection to the toggle of its section, and no other selection moves', () => {
  const parent = { children: [child(2)] }
  const sections = [deskRows([run(1, parent)]), inProgressRows([progress(1, parent), progress(4, parent)])]
  const [, [first, other]] = sections
  assert.equal(selectionAfterCollapse(sections, first.children[0].key, 1), first.childrenToggle?.key)
  for (const key of [first.key, other.children[0].key, null]) {
    assert.equal(selectionAfterCollapse(sections, key, 1), key)
  }
})

test("a Parent's toggle counts its Child Runs, and those in each state, what needs you first", () => {
  const states = ['completed', 'queued', 'running', 'cancelled', 'asking', 'at_gate', 'failed', 'running'] as const
  const [row] = inProgressRows([
    progress(1, { children: states.map((state, i) => child(i + 2, { state })) }),
  ])
  assert.equal(row.childrenToggle?.runId, 1)
  assert.equal(row.childrenToggle?.count, '8 Child Runs')
  assert.deepEqual(row.childrenToggle?.states, [
    { label: 'Cancelled', tone: 'failed', count: 1 },
    { label: 'Failed', tone: 'failed', count: 1 },
    { label: 'Has questions', tone: 'gate', count: 1 },
    { label: 'At a Gate', tone: 'gate', count: 1 },
    { label: 'Running', tone: 'active', count: 2 },
    { label: 'Queued', tone: 'quiet', count: 1 },
    { label: 'Completed', tone: 'done', count: 1 },
  ])
})

test('one Child Run is counted in the singular, and a Run with none has no toggle', () => {
  assert.deepEqual(childrenSummary([{ stateLabel: 'Queued', tone: 'quiet' }]), {
    count: '1 Child Run',
    states: [{ label: 'Queued', tone: 'quiet', count: 1 }],
  })
  assert.deepEqual(
    [...deskRows([run(1), session(2)]), ...inProgressRows([progress(3)]), ...toReviewRows([review(4)])].map(
      (row) => row.childrenToggle,
    ),
    [null, null, null, null],
  )
})

test('a Child Run is labelled with its Parent', () => {
  const [row] = deskRows([run(2, { parent_run_id: 1, parent_task_title: 'The big one' })])
  assert.ok(row.details.includes('Child of The big one'))
})

const READ_AT = Date.parse('2026-03-10T12:00:00Z')
const agoOf = (needs_you_since: string | null) =>
  deskRows([run(1, { needs_you_since }), { ...session(2), needs_you_since }], READ_AT).map((row) => row.since?.ago)

test('a Needs you row says how long ago it began to need you, and when', () => {
  for (const [since, ago] of [
    ['2026-03-10T11:59:01Z', '<1 min ago'],
    ['2026-03-10T11:48:00Z', '12 min ago'],
    ['2026-03-10T09:57:00Z', '2 h 3 min ago'],
    ['2026-03-09T08:00:00Z', '1 d 4 h ago'],
    ['2026-02-15T08:00:00Z', '23 d 4 h ago'],
    ['2026-03-10T12:05:00Z', '<1 min ago'], // this device's clock is behind
  ]) {
    assert.deepEqual(agoOf(since), [ago, ago], since)
  }
  const [row] = deskRows([run(1, { needs_you_since: '2026-03-10T11:48:00Z' })], READ_AT)
  assert.equal(row.since?.at, '2026-03-10T11:48:00Z')
})

test('a Needs you row whose time is not known has none', () => {
  const rows = deskRows([run(1, { needs_you_since: null }), run(2), session(3)], READ_AT)
  assert.ok(rows.every((row) => !('since' in row)))
})

test('no row of another section, or of a nested Child Run, says how long ago it began to need you', () => {
  const [parent] = deskRows([run(1, { needs_you_since: '2026-03-10T11:48:00Z', children: [child(2)] })], READ_AT)
  const rows = [
    ...inProgressRows([progress(3)], READ_AT),
    ...queuedRows([progress(4, { state: 'queued' })], READ_AT),
    ...toReviewRows([review(5)]),
    ...parent.children,
  ]
  assert.equal(rows.length, 4)
  assert.ok(rows.every((row) => !('since' in row)))
})

test('a Run with no Track or Step yet leaves them out', () => {
  const [row] = deskRows([run(1, { track: null, step_key: null })])
  assert.deepEqual(row.details, [])
})

test('a Session row opens its Terminal', () => {
  const [row] = deskRows([session(4)])
  assert.equal(row.stateLabel, 'Session: Needs input')
  assert.deepEqual(row.opens, { to: 'terminal', taskId: 4 })
})

const progress = (run_id: number, over: Partial<InProgressRun> = {}): InProgressRun => ({
  project_id: 1,
  project_name: 'Mine',
  task_id: run_id * 10, task_number: run_id * 10,
  task_title: `Task ${run_id}`,
  run_id,
  state: 'running',
  track: 'small',
  step_key: 'build',
  queued_for: null,
  queued_reset: null,
  held_by: [],
  children: [],
  ...over,
})
const review = (run_id: number, over: Partial<ToReviewRun> = {}): ToReviewRun => ({
  project_id: 1,
  project_name: 'Mine',
  task_id: run_id * 10, task_number: run_id * 10,
  task_title: `Task ${run_id}`,
  run_id,
  state: 'completed',
  track: 'small',
  step_key: 'build',
  pull_request_url: null,
  ready: true,
  children: [],
  ...over,
})

test('an In progress row names its Task, Project, state, Track and Step and opens its Run', () => {
  const [row] = inProgressRows([progress(3)])
  assert.deepEqual(row, {
    key: 'in-progress-run-3',
    taskId: 30,
    taskNumber: 30,
    taskTitle: 'Task 3',
    projectId: 1,
    projectName: 'Mine',
    stateLabel: 'Running',
    tone: 'active',
    details: ['small Track', 'Step build'],
    opens: { to: 'run', runId: 3 },
    children: [],
    childrenToggle: null,
    activity: null,
    waiting: null,
  })
})

test('a Queued row says what it waits for on a line of its own, and a Running one says nothing of waiting', () => {
  const [queued] = queuedRows([progress(1, { state: 'queued', queued_for: 'cap' })])
  assert.equal(queued.waiting, 'waiting for a free place')
  const [readOnly] = queuedRows([progress(3, { state: 'queued', queued_for: 'read_only_cap' })])
  assert.equal(readOnly.waiting, 'waiting for a free place for read-only steps')
  assert.ok(!queued.details.some((d) => d.startsWith('waiting')))
  const [running] = inProgressRows([progress(2, { queued_for: 'cap' })])
  assert.equal(running.waiting, null)
})

test('a Parent Run row nests its Child Runs with state and Step, each opening its Run', () => {
  const [row] = inProgressRows([
    progress(1, {
      state: 'at_join',
      children: [
        { run_id: 2, task_id: 20, task_number: 20, task_title: 'Sub', state: 'queued', step_key: 'build', queued_for: 'blocker' },
        { run_id: 3, task_id: 30, task_number: 30, task_title: 'Other', state: 'running', step_key: null, queued_for: null },
      ],
    }),
  ])
  assert.deepEqual(row.children, [
    { key: 'in-progress-run-1/run-2', taskId: 20, taskNumber: 20, taskTitle: 'Sub', projectId: 1, stateLabel: 'Queued', tone: 'quiet', details: ['Step build'], opens: { to: 'run', runId: 2 }, waiting: 'waiting for the Child Run it builds on' },
    { key: 'in-progress-run-1/run-3', taskId: 30, taskNumber: 30, taskTitle: 'Other', projectId: 1, stateLabel: 'Running', tone: 'active', details: [], opens: { to: 'run', runId: 3 }, waiting: null },
  ])
})

test('a To review row says whether a Pull request is open and opens its Run', () => {
  const [plain, open] = toReviewRows([
    review(1),
    review(2, { pull_request_url: 'https://example.test/pull/2' }),
  ])
  assert.equal(plain.stateLabel, 'Ready to merge')
  assert.ok(!plain.details.some((d) => d.includes('Pull request')))
  assert.ok(open.details.includes('Pull request open'))
  assert.deepEqual(open.opens, { to: 'run', runId: 2 })
})

test('the Project filter applies to every section', () => {
  const desk = {
    needs_you: [run(1), run(2, { project_id: 2 })],
    in_progress: [progress(3), progress(4, { project_id: 2 })],
    to_review: [review(5), review(6, { project_id: 2 })],
    intake: [],
  }
  const only = filterDesk(desk, 2)
  assert.deepEqual(
    [only.needs_you, only.in_progress, only.to_review].map((l) => l.map((i) => i.project_id)),
    [[2], [2], [2]],
  )
  assert.equal(filterDesk(desk, null).in_progress.length, 2)
})

test('a row is the open one when it opens the Run whose page is shown', () => {
  assert.equal(opensRun({ to: 'run', runId: 4 }, 4), true)
  assert.equal(opensRun({ to: 'run', runId: 4 }, 5), false)
  assert.equal(opensRun({ to: 'run', runId: 4 }, null), false)
  assert.equal(opensRun({ to: 'terminal', taskId: 4 }, 4), false)
})

test('a row is toned by its state: what needs you apart from what works or waits', () => {
  assert.equal(deskRows([run(1, { state: 'failed' })])[0].tone, 'failed')
  assert.equal(deskRows([run(1, { state: 'cancelled' })])[0].tone, 'failed')
  assert.equal(deskRows([run(1, { state: 'asking', has_questions: true })])[0].tone, 'gate')
  assert.equal(deskRows([session(1)])[0].tone, 'gate')
  assert.equal(queuedRows([progress(1, { state: 'queued' })])[0].tone, 'quiet')
  assert.equal(toReviewRows([review(1)])[0].tone, 'done')
})

const NOW = Date.parse('2026-12-12T12:10:00Z')

test('an In progress row shows its Activity line, with its age for the hover and no timestamp', () => {
  const [row] = inProgressRows(
    [progress(1, { activity_line: 'running tests on the marker helper', activity_at: '2026-12-12T12:07:00' })],
    NOW,
  )
  assert.deepEqual(row.activity, {
    line: 'running tests on the marker helper',
    age: 'Updated 3 min ago',
    kind: 'run',
  })
  assert.ok(!row.details.some((d) => d.includes('12:07')))
})

test('an In progress row has no Activity line where there is none or the setting is Off', () => {
  const [none, off] = inProgressRows(
    [progress(1), progress(2, { activity_line: null, activity_at: null })],
    NOW,
  )
  assert.equal(none.activity, null)
  assert.equal(off.activity, null)
})

test('only In progress rows carry an Activity line', () => {
  assert.equal(deskRows([run(1, { state: 'failed' })])[0].activity, null)
  assert.equal(toReviewRows([review(1)])[0].activity, null)
})

test("an Activity line's kind is named by its first word that names one", () => {
  assert.equal(activityKind('Writing the migration for activity lines'), 'edit')
  assert.equal(activityKind('Fixing the failing desk test'), 'edit')
  assert.equal(activityKind('Running pytest on the backend'), 'run')
  assert.equal(activityKind('Investigating failed pytest test for API event changes'), 'read')
  assert.equal(activityKind('Adding a test for the marker helper'), 'edit')
  assert.equal(activityKind('Thinking about the approach'), 'work')
  assert.equal(activityKind(''), 'work')
})

test('only In progress rows say what they wait for', () => {
  assert.equal(deskRows([run(1, { state: 'queued' })])[0].waiting, null)
  assert.equal(toReviewRows([review(1)])[0].waiting, null)
})

test('a row names the Parent Task of its Task, for a Run and for a Session', () => {
  const [runRow, sessionRow] = deskRows([
    run(1, { parent_title: 'The spec' }),
    { ...session(2), parent_title: 'The spec' },
  ])
  assert.equal(runRow.details[0], 'Under The spec')
  assert.deepEqual(sessionRow.details, ['Under The spec'])
})

test('a Queued Run waiting for its Task says which blockers it waits for', () => {
  const [row] = queuedRows([
    progress(1, {
      state: 'queued',
      step_key: null,
      queued_for: 'task_blocked',
      held_by: [{ id: 4, number: 4, title: 'Set up', state: 'open' }],
    }),
  ])
  assert.equal(row.waiting, 'waiting for T-4')
})

test('a Run cancelled for a dropped blocker names the blocker among its details', () => {
  const [row] = deskRows([
    run(1, { state: 'cancelled', dropped_blocker_id: 12, dropped_blocker_number: 12, dropped_blocker_title: 'Set up' }),
  ])
  assert.ok(row.details.includes('Blocker T-12 Set up dropped'))
})

const child = (run_id: number, over: Partial<ChildRunItem> = {}): ChildRunItem => ({
  run_id,
  task_id: run_id * 10, task_number: run_id * 10,
  task_title: `Task ${run_id}`,
  state: 'running',
  step_key: 'build',
  queued_for: null,
  ...over,
})

test("every row leads to its own Task and Project, a Child Run's to its own Task and not its Parent's", () => {
  const over = { project_id: 2, children: [child(5)] }
  const ids = (row: { taskId: number; projectId: number }) => [row.taskId, row.projectId]
  const [needsYou, ofSession] = deskRows([run(1, over), session(7, 3)])
  assert.deepEqual(ids(ofSession), [7, 3])
  for (const row of [needsYou, ...inProgressRows([progress(1, over)]), ...toReviewRows([review(1, over)])]) {
    assert.deepEqual(ids(row), [10, 2])
    assert.deepEqual(row.children.map(ids), [[50, 2]])
  }
})

test('a Queued Child Run says what it waits for in every section, and one in another state does not', () => {
  const children = [
    child(2, { state: 'queued', queued_for: 'blocker' }),
    child(3, { state: 'queued', step_key: null, queued_for: 'cap' }),
    child(4, { queued_for: 'cap' }),
    child(5, { state: 'queued' }),
  ]
  for (const [row] of [
    deskRows([run(1, { children })]),
    inProgressRows([progress(1, { children })]),
    toReviewRows([review(1, { children })]),
  ]) {
    assert.deepEqual(
      row.children.map((c) => c.waiting),
      ['waiting for the Child Run it builds on', 'waiting for a free place', null, null],
    )
  }
})

test("a Child Run's Activity line is led by its title only while two or more are Running", () => {
  const activity = {
    state: 'at_join' as const,
    activity_line: 'running tests on the marker helper',
    activity_at: '2026-12-12T12:07:00',
  }
  const adds = child(2, { task_title: 'Add the migration' })
  const rows = inProgressRows(
    [
      progress(1, { ...activity, activity_run_id: 2, children: [adds, child(3)] }),
      progress(1, { ...activity, activity_run_id: 2, children: [adds, child(3, { state: 'queued' })] }),
      progress(1, { ...activity, activity_run_id: null, children: [adds, child(3)] }),
    ],
    NOW,
  )
  assert.deepEqual(
    rows.map((row) => row.activity?.line),
    [
      'Add the migration: running tests on the marker helper',
      'running tests on the marker helper',
      'running tests on the marker helper',
    ],
  )
  // "Add" in the title would make it `edit`.
  assert.deepEqual(rows.map((row) => row.activity?.kind), ['run', 'run', 'run'])
  assert.equal(rows[0].activity?.age, 'Updated 3 min ago')
})

test('an In progress Run whose Agent step runs shows its time, and the time left once near', () => {
  const now = Date.parse('2026-12-17T11:00:00Z')
  const started = (minutesAgo: number) => new Date(now - minutesAgo * 60_000).toISOString()
  const [plenty] = inProgressRows(
    [progress(1, { attempt_started_at: started(42), time_limit_minutes: 60 })],
    now,
  )
  assert.deepEqual(plenty.time, { used: '42 of 60 min', nearLeft: null })
  const [near] = inProgressRows(
    [progress(1, { attempt_started_at: started(52), time_limit_minutes: 60 })],
    now,
  )
  assert.deepEqual(near.time, { used: '52 of 60 min', nearLeft: '8 min left' })
  // A Parent Run, whose Child Runs run, has none of its own.
  const [parent] = inProgressRows([progress(1, { state: 'at_join' })], now)
  assert.equal(parent.time, undefined)
})

test('the Queued items go to Queued and the rest stay In progress, each in order', () => {
  const items = [
    progress(1, { state: 'queued' }),
    progress(2),
    progress(3, { state: 'at_join', children: [{ run_id: 9, task_id: 90, task_number: 90, task_title: 'Sub', state: 'queued', step_key: null, queued_for: 'cap' }] }),
    progress(4, { state: 'queued' }),
    progress(5),
  ]
  assert.deepEqual(inProgressRows(items).map((r) => r.key), [
    'in-progress-run-2',
    'in-progress-run-3',
    'in-progress-run-5',
  ])
  assert.deepEqual(queuedRows(items).map((r) => r.key), ['queued-run-1', 'queued-run-4'])
})

const stubRow = (key: string, runId: number, childIds: number[] = []) => ({
  ...inProgressRows([progress(runId, { children: childIds.map((id) => ({ run_id: id, task_id: id, task_number: id, task_title: 'C', state: 'running' as const, step_key: null, queued_for: null })) })])[0],
  key,
})

test('selectableRows leaves out the stops of folded sections, Child Runs included', () => {
  const a = [stubRow('a', 1)]
  const b = [stubRow('b', 2, [3])]
  const c = [stubRow('c', 4)]
  const expanded = new Set([2])
  assert.equal(selectableRows([a, b, c], expanded).length, 5)
  assert.deepEqual(selectableRows([a, b, c], expanded, [false, true, false]).map((s) => s.key), ['a', 'c'])
})

test('after a section folds, the selection moves to the first stop after it, or to none', () => {
  const a = [stubRow('a', 1)]
  const b = [stubRow('b', 2)]
  const c = [stubRow('c', 3)]
  const none = new Set<number>()
  assert.equal(selectionAfterSectionFold([a, b, c], [false, false, false], 1, 'b', none), 'c')
  assert.equal(selectionAfterSectionFold([a, b, c], [false, false, true], 1, 'b', none), null)
  assert.equal(selectionAfterSectionFold([a, b, c], [false, false, false], 2, 'c', none), null)
  assert.equal(selectionAfterSectionFold([a, b, c], [false, false, false], 1, 'a', none), 'a')
  assert.equal(selectionAfterSectionFold([a, b, c], [false, false, false], 1, null, none), null)
  // On a shown Child Run, or the line of Child Runs, of a row in the section folded.
  const parent = [stubRow('p', 5, [6])]
  const open = new Set([5])
  const childKey = parent[0].children[0].key
  const lineKey = parent[0].childrenToggle!.key
  assert.equal(selectionAfterSectionFold([a, parent, c], [false, false, false], 1, childKey, open), 'c')
  assert.equal(selectionAfterSectionFold([a, parent, c], [false, false, false], 1, lineKey, open), 'c')
})

test('rows contain the open Run as a row or as a Child Run', () => {
  const rows = [stubRow('a', 1), stubRow('b', 2, [3])]
  assert.equal(rowsContainOpenRun(rows, 1), true)
  assert.equal(rowsContainOpenRun(rows, 3), true)
  assert.equal(rowsContainOpenRun(rows, 4), false)
  assert.equal(rowsContainOpenRun(rows, null), false)
})

test('a ready Run to review says so in the finished tone, and any other has no colour', () => {
  const [ready, other] = toReviewRows([review(1), review(2, { ready: false })])
  assert.deepEqual([ready.stateLabel, ready.tone], ['Ready to merge', 'done'])
  assert.deepEqual([other.stateLabel, other.tone], ['Completed', 'quiet'])
})

test('a Completed Run under Needs you says it is not ready to merge, why, and waits on you', () => {
  const [row] = deskRows([run(1, { state: 'completed', merge_reason: 'The suite is failed.' })])
  assert.deepEqual(
    [row.stateLabel, row.tone, row.reason],
    ['Not ready to merge', 'gate', 'The suite is failed.'],
  )
})

test('a Run that failed at its Merge step stays Failed and says why it is not ready', () => {
  const [row] = deskRows([run(1, { state: 'failed', merge_reason: 'It conflicts.' })])
  assert.deepEqual([row.stateLabel, row.tone, row.reason], ['Failed', 'failed', 'It conflicts.'])
})

test('an item with no verdict to tell has no reason line', () => {
  assert.equal(deskRows([run(1, { state: 'failed' })])[0].reason, undefined)
  assert.equal(deskRows([session(1)])[0].reason, undefined)
  assert.equal(toReviewRows([review(1)])[0].reason, undefined)
})

test('the reason a Run is not ready shows no Markdown backticks', () => {
  const [row] = deskRows([run(1, { state: 'completed', merge_reason: '`prove.result` is `failed`.' })])
  assert.equal(row.reason, 'prove.result is failed.')
})

const intake = [
  { project_id: 2, project_name: 'Atlas', count: 1 },
  { project_id: 1, project_name: 'zither', count: 6 },
]

test('Intake has a row per Project, in the order given, that opens its Board', () => {
  assert.deepEqual(intakeRows(intake), [
    {
      key: 'intake-project-2',
      projectId: 2,
      projectName: 'Atlas',
      count: 1,
      opens: { to: 'intake', projectId: 2 },
      children: [],
      childrenToggle: null,
    },
    {
      key: 'intake-project-1',
      projectId: 1,
      projectName: 'zither',
      count: 6,
      opens: { to: 'intake', projectId: 1 },
      children: [],
      childrenToggle: null,
    },
  ])
})

test('the Project filter narrows Intake, which the number on the Desk tab never counts', () => {
  const desk = { needs_you: [], in_progress: [], to_review: [], intake }

  assert.deepEqual(filterDesk(desk, 1).intake, [intake[1]])
  assert.deepEqual(filterDesk(desk, null).intake, intake)
  assert.equal(deskNavCount(desk.needs_you), null)
})

test('the selection moves onto the rows of Intake, and not while it is folded', () => {
  const rows = intakeRows(intake)

  assert.deepEqual(
    selectableRows([[], rows], new Set()).map((stop) => stop.key),
    ['intake-project-2', 'intake-project-1'],
  )
  assert.deepEqual(selectableRows([[], rows], new Set(), [false, true]), [])
})

test('a Run at the Gate of a suggestion asks its question, without cdeck’s own Step', () => {
  const suggestion = { run_id: 1, question: 'Duplicate of T-12?' } as NeedsYouRun['suggestion']
  const [row] = deskRows([run(1, { step_key: 'cdeck:suggestion', suggestion })])
  assert.equal(row.stateLabel, 'Duplicate of T-12?')
  assert.equal(row.tone, 'gate')
  assert.deepEqual(row.details, ['small Track'])
})
