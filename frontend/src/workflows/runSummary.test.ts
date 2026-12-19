import assert from 'node:assert/strict'
import { test } from 'node:test'
import {
  runningTime,
  cardRunLine,
  cancelQuestion,
  cardRunLinks,
  mergeApprovalLine,
  runLinks,
  cancelledNote,
  cancelledWithParent,
  formatDuration,
  reviewNotice,
  queuedReason,
  heldNote,
  isWaitingRun,
  oldBranchApplies,
  waitingKey,
  TEXT_UNREADABLE_WARNING,
  oldBranchWarning,
  queuedShort,
  totalCost,
} from './runSummary.ts'

const summary = (state: string, step_key: string | null = 'triage') => ({
  task_id: 1,
  run_id: 7,
  workflow_name: 'Triage',
  state,
  step_key,
  finished_at: null,
})

/** The Card's Run line as it reads: its state, then what follows it. */
const lineText = (run: Parameters<typeof cardRunLine>[0]) => {
  const line = cardRunLine(run)
  return line && (line.detail ? `${line.state} · ${line.detail}` : line.state)
}

test('a Running Run says so on the Card, then the name of its Step', () => {
  assert.deepEqual(cardRunLine(summary('running')), {
    runId: 7,
    tone: 'working',
    icon: 'pulse',
    state: 'Running',
    detail: 'triage',
  })
})

test('a Queued Run says so on the Card, then its Step and why it waits', () => {
  assert.deepEqual(cardRunLine(summary('queued')), {
    runId: 7,
    tone: 'queued',
    icon: 'hourglass',
    state: 'Queued',
    detail: 'triage',
  })
  const waiting = { ...summary('queued'), queued_for: 'worktree' }
  assert.equal(cardRunLine(waiting)?.detail, 'triage · waiting for its Worktree')
})

test('a Run that has not reached a Step says only that it is Queued, and why where known', () => {
  assert.equal(cardRunLine(summary('queued', null))?.state, 'Queued')
  assert.equal(cardRunLine(summary('queued', null))?.detail, null)
  const waiting = { ...summary('queued', null), queued_for: 'cap' }
  assert.equal(cardRunLine(waiting)?.detail, 'waiting for a free place')
})

test('a Run that ended is a quiet Last Run line', () => {
  assert.deepEqual(cardRunLine(summary('completed')), {
    runId: 7,
    tone: 'quiet',
    icon: null,
    state: 'Last Run: Completed',
    detail: null,
  })
  assert.equal(cardRunLine(summary('cancelled'))?.state, 'Last Run: Cancelled')
})

test('a Failed Run is tinted rose and one At a Gate amber, each with its state in words', () => {
  assert.equal(cardRunLine(summary('failed'))?.tone, 'failed')
  assert.equal(cardRunLine(summary('failed'))?.state, 'Failed')
  assert.equal(cardRunLine(summary('at_gate'))?.tone, 'gate')
  assert.equal(cardRunLine(summary('at_gate'))?.state, 'At a Gate')
})

test('a Task that has had no Run has no line', () => {
  assert.equal(cardRunLine(undefined), null)
})

test('a Run At a Join is a working line, not a tinted one, as it waits on no one', () => {
  const line = cardRunLine(summary('at_join'))
  assert.equal(line?.tone, 'working')
  assert.equal(line?.state, 'At a Join')
})

test('durations read in seconds, minutes and hours', () => {
  assert.equal(formatDuration(1200), '1.2 s')
  assert.equal(formatDuration(125_000), '2 min 5 s')
  assert.equal(formatDuration(3_700_000), '1 h 1 min')
  assert.equal(formatDuration(null), 'unknown')
})

test('a local Attempt adds nothing to the cost of a Run and is not one whose cost is unknown', () => {
  const local = { cost_usd: null, state: 'succeeded', backend: 'ollama' }
  assert.equal(totalCost([{ attempts: [local] }]), 'Total cost none (local)')
  const claude = { cost_usd: 0.5, state: 'succeeded', backend: null }
  assert.equal(totalCost([{ attempts: [local, claude] }]), 'Total cost $0.50 (estimate)')
})

test('the cost of a Run with Codex Attempts says Codex cost is not reported, never $0', () => {
  const codex = { cost_usd: null, state: 'succeeded', token_limit: 2_000_000 }
  const claude = { cost_usd: 0.5, state: 'succeeded', token_limit: null }
  assert.equal(totalCost([{ attempts: [codex] }]), 'Total cost not reported')
  assert.equal(
    totalCost([{ attempts: [codex, claude] }]),
    'Total cost $0.50 (estimate) · Codex cost not reported',
  )
})

const steps = (...attempts: [number | null, string?][][]) =>
  attempts.map((of) => ({
    attempts: of.map(([cost_usd, state = 'succeeded']) => ({ cost_usd, state })),
  }))

test('a Run totals the cost of every Attempt of every Step, as an estimate', () => {
  assert.equal(totalCost(steps([[1, 'failed'], [0.2]], [], [[0.03]])), 'Total cost $1.23 (estimate)')
})

test('costs are added unrounded and only the total is rounded', () => {
  assert.equal(totalCost(steps([[0.004], [0.004]])), 'Total cost $0.01 (estimate)')
})

test('a total over Attempts of unknown cost is a minimum that says how many it leaves out', () => {
  assert.equal(
    totalCost(steps([[1.23], [null, 'failed']])),
    "At least $1.23 (estimate) · 1 Attempt's cost unknown",
  )
  assert.equal(
    totalCost(steps([[1.23], [null, 'failed'], [null, 'cancelled']])),
    "At least $1.23 (estimate) · 2 Attempts' costs unknown",
  )
})

test('a running Attempt is said to be running, not counted among the unknown costs', () => {
  assert.equal(
    totalCost(steps([[1.23], [null, 'running']])),
    'At least $1.23 (estimate) · 1 Attempt still running',
  )
  assert.equal(
    totalCost(steps([[1.23], [null, 'failed'], [null, 'running']])),
    "At least $1.23 (estimate) · 1 Attempt's cost unknown · 1 Attempt still running",
  )
})

test('a total with no known cost is unknown, whether the Attempts ended or not', () => {
  assert.equal(totalCost(steps([[null, 'failed']])), 'Total cost unknown')
  assert.equal(totalCost(steps([[null, 'running']])), 'Total cost unknown')
})

test('a reported cost of zero is a known cost', () => {
  assert.equal(totalCost(steps([[0]])), 'Total cost $0.00 (estimate)')
})

test('a Run with no Attempts has no total', () => {
  assert.equal(totalCost(steps([], [])), null)
  assert.equal(totalCost([]), null)
})

test('the question before a Cancel names the Workflow and the Task', () => {
  const question = cancelQuestion({ workflow_name: 'Triage', task_title: 'Fix it' })
  assert.match(question, /Triage/)
  assert.match(question, /Fix it/)
})

test('a Cancelled Run says whether the user did it, and a Run not Cancelled says nothing', () => {
  assert.equal(cancelledNote({ state: 'cancelled', cancelled_by: 'user' }), 'Cancelled by you.')
  assert.match(cancelledNote({ state: 'cancelled', cancelled_by: 'task_done' }) ?? '', /Done/)
  assert.equal(cancelledNote({ state: 'cancelled', cancelled_by: null }), 'Cancelled.')
  assert.equal(cancelledNote({ state: 'failed', cancelled_by: null }), null)
})

test('an Asking Run is an amber line reading Has questions', () => {
  assert.deepEqual(cardRunLine(summary('asking')), {
    runId: 7,
    tone: 'gate',
    icon: 'needsInput',
    state: 'Has questions',
    detail: null,
  })
})

test('the review notice is shown once a Run reached a step that changes files', () => {
  assert.match(String(reviewNotice({ reached_file_changing_step: true })), /stranger's pull request/)
  assert.equal(reviewNotice({ reached_file_changing_step: false }), null)
})

test('a Queued Run on the Card says what it waits for', () => {
  for (const [queued_for, text] of [
    ['stopping', 'Queued · triage · waiting for a cancelled step to stop'],
    ['cap', 'Queued · triage · waiting for a free place'],
    ['read_only_cap', 'Queued · triage · waiting for a free place for read-only steps'],
    ['ceiling', 'Queued · triage · waiting for a free place across all Projects'],
    ['session', 'Queued · triage · waiting for its Session to end'],
    ['worktree', 'Queued · triage · waiting for its Worktree'],
    ['plan_limit', 'Queued · triage · waiting for the Plan limits'],
  ]) {
    assert.equal(lineText({ ...summary('queued'), queued_for }), text)
  }
})

test('a Running Run says nothing of waiting, whatever the summary holds', () => {
  assert.equal(lineText({ ...summary('running'), queued_for: 'cap' }), 'Running · triage')
})

test('the Run page says why a Queued Run waits, and when a Plan limit resets', () => {
  const at = (utc: string) => `at ${utc}`
  assert.match(
    queuedReason({ state: 'queued', queued_for: 'stopping' }, at) ?? '',
    /cancelled Agent step on this Task is still stopping/,
  )
  assert.match(queuedReason({ state: 'queued', queued_for: 'cap' }, at) ?? '', /another Agent step/)
  assert.match(
    queuedReason({ state: 'queued', queued_for: 'read_only_cap' }, at) ?? '',
    /as many read-only steps are running as the limit for them allows/,
  )
  assert.match(
    queuedReason({ state: 'queued', queued_for: 'ceiling' }, at) ?? '',
    /As many Agent steps are running across all Projects as the ceiling allows/,
  )
  assert.match(queuedReason({ state: 'queued', queued_for: 'session' }, at) ?? '', /Session/)
  const held = queuedReason(
    { state: 'queued', queued_for: 'plan_limit', queued_reset: '2027-01-15T08:00:00+00:00' },
    at,
  )
  assert.match(held ?? '', /Plan limit is at or above the threshold/)
  assert.match(held ?? '', /resets at at 2027-01-15T08:00:00\+00:00/)
})

test('there is no reason for a Run that is not Queued or has none recorded', () => {
  assert.equal(queuedReason({ state: 'running', queued_for: 'cap' }), null)
  assert.equal(queuedReason({ state: 'queued', queued_for: null }), null)
})

const link = (run_id: number, state = 'queued') => ({
  run_id,
  task_title: `Task ${run_id}`,
  workflow_name: 'Implement',
  state,
})

test('a Child Run links to its Parent Run and says what approved it', () => {
  const links = runLinks({
    parent: link(3, 'running'),
    approval: { gate: 'ok', answer: 'go' },
    children: [],
  })

  assert.deepEqual(links.parent, {
    runId: 3,
    text: 'Child Run of Implement on “Task 3”',
  })
  assert.equal(links.approval, 'Approved by your Answer “go” at Gate ok.')
  assert.deepEqual(links.children, [])
})

test('a Parent Run links to each Child Run with its state', () => {
  const links = runLinks({
    parent: null,
    approval: null,
    children: [link(8), link(9, 'failed')],
  })

  assert.equal(links.parent, null)
  assert.deepEqual(links.children, [
    { runId: 8, text: 'Task 8 · Queued' },
    { runId: 9, text: 'Task 9 · Failed' },
  ])
})

test('cancelling a Parent Run says its unfinished Child Runs are cancelled too', () => {
  const asked = cancelQuestion({
    workflow_name: 'Plan',
    task_title: 'Big',
    children: [
      { state: 'running' },
      { state: 'completed' },
      { state: 'queued' },
    ],
  })
  assert.match(asked, /2 unfinished Child Runs are cancelled too/)
  assert.doesNotMatch(
    cancelQuestion({ workflow_name: 'Plan', task_title: 'Big' }),
    /Child/,
  )
})

test('a Card links a Child Run to its Parent Run and a Parent Run to its Child Runs', () => {
  const child = { ...summary('running'), parent_run_id: 4, child_run_count: 0 }
  const parent = {
    ...summary('completed'),
    child_run_count: 3,
    parent_run_id: null,
  }

  assert.deepEqual(cardRunLinks(child), [
    { runId: 4, text: 'Child Run · open the Parent Run' },
  ])
  assert.deepEqual(cardRunLinks(parent), [{ runId: 7, text: '3 Child Runs' }])
  assert.deepEqual(cardRunLinks(summary('running')), [])
  assert.deepEqual(cardRunLinks(undefined), [])
})

test('a Card says that a Child Run whose Issue was edited holds the text cdeck wrote', () => {
  const edited = { ...summary('queued'), parent_run_id: 4, issue_edit_note: 'The Issue was edited.' }

  assert.deepEqual(cardRunLinks(edited).at(-1), {
    runId: 7,
    text: 'Issue was edited after cdeck wrote it',
  })
  assert.equal(
    cardRunLinks({ ...edited, issue_edit_note: null }).some((l) => /edited/.test(l.text)),
    false,
  )
})

test('a Child Run cancelled for its blocker says so, and a waiting one says what ends its wait', () => {
  assert.match(
    cancelledNote({ state: 'cancelled', cancelled_by: 'blocker_cancelled' }) ?? '',
    /Child Run it builds on was Cancelled/,
  )
  const waiting = queuedReason({ state: 'queued', queued_for: 'blocker' }) ?? ''
  assert.match(waiting, /Cancelled too/)
  assert.match(waiting, /Fails, this waits for its Retry/)
})

test('a Child Run cancelled with its Parent says so and points to the Parent', () => {
  const child = { state: 'cancelled', cancelled_by: 'parent_cancelled', parent: { run_id: 7, state: 'cancelled' } }
  assert.equal(
    cancelledNote(child),
    'Cancelled because its Parent Run was Cancelled. Retry the Parent Run to carry it on.',
  )
  assert.equal(cancelledWithParent(child), 7)
  assert.equal(cancelledWithParent({ ...child, cancelled_by: 'user' }), null)
})

test('a Failed Child Run whose Parent was Cancelled points to the Parent', () => {
  const child = { state: 'failed', cancelled_by: null, parent: { run_id: 7, state: 'cancelled' } }
  assert.equal(cancelledWithParent(child), 7)
  assert.match(cancelledNote(child) ?? '', /Parent Run was Cancelled\. Retry the Parent Run/)
  const waiting = { ...child, parent: { run_id: 7, state: 'running' } }
  assert.equal(cancelledWithParent(waiting), null)
  assert.equal(cancelledNote(waiting), null)
})

test('a Failed Child Run whose Parent Failed or Completed points to the Parent', () => {
  for (const parentState of ['failed', 'completed']) {
    const child = { state: 'failed', cancelled_by: null, parent: { run_id: 7, state: parentState } }
    assert.equal(cancelledWithParent(child), 7)
    assert.equal(
      cancelledNote(child),
      "Failed, and its Parent Run has ended, so it can't be retried on its own.",
    )
  }
})

test('a Failed Child Run given up says why', () => {
  assert.match(
    cancelledNote({ state: 'cancelled', cancelled_by: 'given_up' }) ?? '',
    /Given up: its Task was finished after it Failed/,
  )
})

test('a Card shows the Combine step by name while it runs, and only then', () => {
  assert.equal(lineText({ ...summary('running'), step_key: 'combine' }), 'Running · combine')
  assert.equal(lineText({ ...summary('completed'), step_key: 'combine' }), 'Last Run: Completed')
})

test('a Run waiting for its Task names the blockers on the Card, and the Run page says it begins nothing', () => {
  const held = [{ id: 4, title: 'Set up', state: 'open' as const }]
  assert.equal(queuedShort('task_blocked', held), 'waiting for T-4')
  assert.equal(
    queuedShort('task_blocked', [...held, { id: 5, title: 'Schema', state: 'open' }, { id: 6, title: 'Docs', state: 'open' }]),
    'waiting for T-4 and 2 more',
  )
  assert.notEqual(queuedShort('task_blocked', held), queuedShort('cap'))
  assert.match(queuedReason({ state: 'queued', queued_for: 'task_blocked', held_by: held }) ?? '', /Blocked.*T-4 Set up/)
  const line = lineText({
    run_id: 1,
    state: 'queued',
    step_key: null,
    queued_for: 'task_blocked',
    held_by: held,
  })
  assert.equal(line, 'Queued · waiting for T-4')
})

test('a Run waiting for a merge says "to be merged", and so does the sheet', () => {
  const unmerged = [{ id: 12, title: 'Schema', state: 'unmerged' as const }]
  const open = { id: 4, title: 'Set up', state: 'open' as const }
  assert.equal(queuedShort('task_blocked', unmerged), 'waiting for T-12 to be merged')
  assert.equal(
    queuedShort('task_blocked', [...unmerged, { id: 13, title: 'Docs', state: 'unmerged' }]),
    'waiting for T-12 and 1 more to be merged',
  )
  assert.equal(queuedShort('task_blocked', [open, ...unmerged]), 'waiting for T-4 and 1 more')
  const reason = (held: Parameters<typeof heldNote>[0]) =>
    queuedReason({ state: 'queued', queued_for: 'task_blocked', held_by: held }) ?? ''
  assert.match(reason(unmerged), /waiting for T-12 Schema to be merged\. T-12 Schema is in Done, but its branch is not merged yet/)
  assert.doesNotMatch(reason(unmerged), /Blocked/)
  assert.match(reason([...unmerged, { id: 13, title: 'Docs', state: 'unmerged' }]), /T-12 Schema, T-13 Docs are in Done, but their branch/)
  const mixed = reason([open, ...unmerged])
  assert.match(mixed, /Blocked.*T-4 Set up/)
  assert.match(mixed, /T-12 Schema is in Done, but its branch is not merged yet/)
  assert.equal(heldNote([]), null)
  assert.match(heldNote([open]) ?? '', /Blocked by T-4 Set up\. The Run will wait.*Done and merged/)
  const waiting = heldNote(unmerged) ?? ''
  assert.match(waiting, /Waiting for T-12 Schema to be merged: T-12 Schema is in Done, but its branch is not merged yet/)
  assert.doesNotMatch(waiting, /Blocked/)
  const both = heldNote([open, ...unmerged]) ?? ''
  assert.match(both, /Blocked by T-4 Set up\. T-12 Schema is in Done, but its branch is not merged yet/)
})

test('a Queued Run freed but not yet begun is never said to wait for a free place', () => {
  assert.equal(queuedReason({ state: 'queued', queued_for: null }), null)
  assert.equal(
    lineText({ run_id: 1, state: 'queued', step_key: null, queued_for: null }),
    'Queued',
  )
})

test('a Run cancelled for a dropped blocker names the blocker', () => {
  const note =
    cancelledNote({
      state: 'cancelled',
      cancelled_by: 'blocker_dropped',
      dropped_blocker_id: 12,
      dropped_blocker_title: 'Set up',
    }) ?? ''
  assert.match(note, /T-12 Set up was dropped as wontfix/)
  assert.match(note, /Dispatch again/)
})

test('a waiting Run warns that a branch made before a blocker merged lacks its work', () => {
  assert.equal(oldBranchWarning([]), null)
  const text = oldBranchWarning([{ id: 4, title: 'Set up' }]) ?? ''
  assert.match(text, /made before T-4 Set up was merged, so it lacks that work/)
  assert.match(text, /merges nothing into it/)
  assert.doesNotMatch(text, /Worktree/)
})

test('only a Queued Run with no Step and no parent is a waiting Run', () => {
  assert.equal(isWaitingRun({ state: 'queued', steps: [] }), true)
  assert.equal(isWaitingRun({ state: 'queued', steps: [{}] }), false)
  assert.equal(isWaitingRun({ state: 'queued', steps: [], parent: { id: 1 } }), false)
  assert.equal(isWaitingRun({ state: 'running', steps: [] }), false)
})

test('the old-branch warning is for any unfinished Run that is no Child Run', () => {
  assert.equal(oldBranchApplies({ state: 'queued' }), true)
  assert.equal(oldBranchApplies({ state: 'running' }), true)
  assert.equal(oldBranchApplies({ state: 'at_gate' }), true)
  assert.equal(oldBranchApplies({ state: 'completed' }), false)
  assert.equal(oldBranchApplies({ state: 'running', parent: { id: 1 } }), false)
})

test('a waiting Run is read again when what it waits for, its state or its Steps change', () => {
  const run = { state: 'queued', steps: [], held_by: [{ id: 4, title: 'a', state: 'open' as const }] }
  const key = waitingKey(run)
  assert.equal(waitingKey({ ...run }), key)
  assert.notEqual(waitingKey({ ...run, held_by: [{ id: 4, title: 'a', state: 'unmerged' }] }), key)
  assert.notEqual(waitingKey({ ...run, held_by: [] }), key)
  assert.notEqual(waitingKey({ ...run, state: 'running' }), key)
  assert.notEqual(waitingKey({ ...run, steps: [{}] }), key)
})

test('a waiting Run whose Issue cannot be read says the Task text could not be checked', () => {
  assert.match(TEXT_UNREADABLE_WARNING, /can.t be told/)
})

test('the Dispatch sheet says a Run may merge only when it really may', () => {
  assert.match(mergeApprovalLine({ merges_without_you: true }) ?? '', /without you.*Dispatching it approves/)
  assert.equal(mergeApprovalLine({ merges_without_you: false }), null)
  assert.equal(mergeApprovalLine({}), null)
})

const START = '2026-12-17T10:00:00'
const at = (minutes: number) => Date.parse(`${START}Z`) + minutes * 60_000

test('a running Attempt counts its time from its start, in whole minutes, against its limit', () => {
  assert.deepEqual(runningTime(START, 60, at(42.3)), {
    used: '42 min of 60 min',
    left: '18 min left',
    near: false,
    short: '42 of 60 min',
  })
  // A start that says it is UTC reads the same.
  assert.equal(runningTime(`${START}+00:00`, 60, at(42.3)).used, '42 min of 60 min')
})

test('with no time limit only the time so far shows', () => {
  assert.deepEqual(runningTime(START, undefined, at(42)), {
    used: '42 min',
    left: null,
    near: false,
    short: '42 min',
  })
})

test('the last minute, and time past the limit while the step stops, say so', () => {
  assert.equal(runningTime(START, 60, at(59.5)).left, 'under 1 min left')
  assert.equal(runningTime(START, 60, at(61)).left, 'time limit reached')
  assert.equal(runningTime(START, 60, at(61)).used, '60 min of 60 min')
  assert.equal(runningTime(START, 60, at(61)).near, true)
})

test('near is ten minutes or less, or a fifth of a limit under 50 minutes', () => {
  // 10 minutes left of 60, and 10.5 minutes left of 60
  assert.equal(runningTime(START, 60, at(50)).near, true)
  assert.equal(runningTime(START, 60, at(49.5)).near, false)
  // 6 minutes left of 30, and 7 minutes left of 30
  assert.equal(runningTime(START, 30, at(24)).near, true)
  assert.equal(runningTime(START, 30, at(23)).near, false)
  assert.equal(runningTime(START, 75, at(50)).near, false) // an extension takes it out of range
})
