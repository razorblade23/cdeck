import assert from 'node:assert/strict'
import { test } from 'node:test'
import {
  acceptOffer,
  answerReply,
  answerToSend,
  askingDock,
  carryOnReply,
  carryOnWarning,
  recommendedReply,
  recommendedBlocked,
  refusedReply,
  canResumeAttempt,
  resumeConfirmation,
  attemptFigures,
  attemptTime,
  nearTimeLimit,
  runningTime,
  attemptRound,
  attemptLabel,
  verifyView,
  reasonWords,
  endedBy,
  cardRunLine,
  describeEvent,
  logLines,
  steeringPending,
  steeringComposer,
  steeringProblem,
  STEERING_LIMIT,
  cancelQuestion,
  cardRunLinks,
  combineView,
  mergeLine,
  stepLabel,
  mergeView,
  resolvedLines,
  checksWaitLine,
  mergeApprovalLine,
  pullRequestName,
  runLinks,
  cancelledNote,
  cancelledWithParent,
  isUnfinished,
  failureDock,
  formatDuration,
  gateDock,
  limitsToSend,
  outlineRows,
  reviewNotice,
  reachedSteps,
  stepsNotReached,
  planLimitLines,
  queuedReason,
  heldNote,
  isWaitingRun,
  oldBranchApplies,
  waitingKey,
  TEXT_UNREADABLE_WARNING,
  oldBranchWarning,
  queuedShort,
  runStateLabel,
  totalCost,
  trackChangeView,
  type OutlineSource,
} from './runView.ts'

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

test('Run states are named as the glossary does', () => {
  assert.equal(runStateLabel('at_gate'), 'At a Gate')
  assert.equal(runStateLabel('running'), 'Running')
  assert.equal(runStateLabel('at_join'), 'At a Join')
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

const attempt = {
  cost_usd: 0.0123,
  turns: 3,
  duration_ms: 90_000,
  limits: { minutes: 30, usd: 5, turns: null },
}

test('an Attempt shows its time and spend against its limits, the spend as an estimate', () => {
  assert.deepEqual(attemptFigures(attempt), {
    time: '1 min 30 s of 30 min',
    spend: '$0.01 of $5.00 (estimate)',
    turns: '3 turns',
    tokens: 'tokens unknown',
  })
})

test('an Attempt on a local Backend shows its cost as none, not unknown', () => {
  const local = { ...attempt, cost_usd: null, backend: 'ollama', limits: { minutes: 30 } }
  assert.equal(attemptFigures(local).spend, 'none (local)')
})

test('a local Attempt adds nothing to the cost of a Run and is not one whose cost is unknown', () => {
  const local = { cost_usd: null, state: 'succeeded', backend: 'ollama' }
  assert.equal(totalCost([{ attempts: [local] }]), 'Total cost none (local)')
  const claude = { cost_usd: 0.5, state: 'succeeded', backend: null }
  assert.equal(totalCost([{ attempts: [local, claude] }]), 'Total cost $0.50 (estimate)')
})

test('an Attempt that never reported its cost does not say it cost nothing', () => {
  const figures = attemptFigures({ ...attempt, cost_usd: null, duration_ms: null })
  assert.equal(figures.spend, 'unknown of $5.00')
  assert.equal(figures.time, 'unknown of 30 min')
})

test('a turn limit, where there is one, is shown', () => {
  const figures = attemptFigures({ ...attempt, limits: { ...attempt.limits, turns: 10 } })
  assert.equal(figures.turns, '3 of 10 turns')
})

const codexAttempt = {
  cost_usd: null,
  turns: null,
  duration_ms: 90_000,
  limits: { minutes: 30, tokens: 2_000_000 },
  token_limit: 2_000_000,
  tokens_used: 12_345,
  tokens: null,
}

test('a Codex Attempt shows its tokens beside the token limit and its cost as not reported', () => {
  assert.deepEqual(attemptFigures(codexAttempt), {
    time: '1 min 30 s of 30 min',
    spend: 'cost not reported',
    turns: 'turns not reported',
    tokens: '12,345 of 2,000,000 tokens',
  })
})

test('a running Codex Attempt that has not been read yet has tokens unknown against the limit', () => {
  const figures = attemptFigures({ ...codexAttempt, tokens_used: null })
  assert.equal(figures.tokens, 'unknown of 2,000,000 tokens')
})

test('a finished Codex Attempt adds the tokens Codex reported by kind', () => {
  const figures = attemptFigures({ ...codexAttempt, tokens: { input: 100, output: 15 } })
  assert.equal(figures.tokens, '12,345 of 2,000,000 tokens · 100 in · 15 out')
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

test('log events read as one line each, saying what kind they are', () => {
  assert.deepEqual(describeEvent({ kind: 'text', text: 'Looking.' }), {
    kind: 'text',
    text: 'Looking.',
  })
  assert.deepEqual(describeEvent({ kind: 'tool_use', summary: 'Bash ls' }), {
    kind: 'tool_use',
    text: 'Bash ls',
  })
  assert.deepEqual(describeEvent({ kind: 'tool_result', status: 'error' }), {
    kind: 'tool_result',
    text: 'The tool failed.',
  })
  assert.deepEqual(describeEvent({ kind: 'permission_denial', summary: 'Bash gh issue' }), {
    kind: 'permission_denial',
    text: 'Denied: Bash gh issue',
  })
  assert.equal(describeEvent({ kind: 'note', text: 'Claude Code started.' })?.text, 'Claude Code started.')
})

test('a usage reading and an event of a kind not known are left out of the log', () => {
  assert.equal(describeEvent({ kind: 'usage', cost_usd: 1 }), null)
  assert.equal(describeEvent({ kind: 'from_the_future' }), null)
})

const PIPELINE: OutlineSource[] = [
  { key: 'triage', type: 'agent', detail: null, branches: [] },
  {
    key: 'route',
    type: 'condition',
    detail: 'triage.outcome',
    branches: [
      { name: 'go', steps: [{ key: 'ask', type: 'gate', detail: null, branches: [] }] },
      { name: 'otherwise', steps: [{ key: 'label', type: 'issue', detail: null, branches: [] }] },
    ],
  },
  { key: 'after', type: 'agent', detail: null, branches: [] },
]

test('only a Run that has not ended can be Cancelled', () => {
  for (const state of ['queued', 'running', 'at_gate']) assert.equal(isUnfinished(state), true)
  for (const state of ['completed', 'failed', 'cancelled']) assert.equal(isUnfinished(state), false)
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

test('a Step a Condition passed by is not a Step the Run reached', () => {
  const steps = [
    { key: 'triage', state: 'succeeded' },
    { key: 'route', state: 'succeeded' },
    { key: 'label', state: 'skipped' },
    { key: 'ask', state: 'running' },
  ]
  assert.deepEqual(
    reachedSteps(steps).map((s) => s.key),
    ['triage', 'route', 'ask'],
  )
})

test('the Steps not reached are those skipped and those the Run never came to, in file order', () => {
  const steps = [
    { key: 'triage', state: 'succeeded' },
    { key: 'route', state: 'succeeded' },
    { key: 'label', state: 'skipped' },
    { key: 'ask', state: 'cancelled' },
  ]
  assert.deepEqual(
    stepsNotReached(steps, PIPELINE).map((r) => r.key),
    ['label', 'after'],
  )
  assert.deepEqual(stepsNotReached([], []), [])
})

test('the outline lists Steps in order, a Condition followed by its branches one level deeper', () => {
  const steps: OutlineSource[] = [
    { key: 'triage', type: 'agent', detail: 'skill', branches: [] },
    {
      key: 'route',
      type: 'condition',
      detail: 'triage.outcome',
      branches: [
        {
          name: 'go',
          steps: [{ key: 'ask', type: 'gate', detail: 'Go?', branches: [] }],
        },
        { name: 'otherwise', steps: [] },
      ],
    },
  ]
  assert.deepEqual(
    outlineRows(steps).map((r) => [r.depth, r.branch ?? r.key]),
    [
      [0, 'triage'],
      [0, 'route'],
      [1, 'go'],
      [2, 'ask'],
      [1, 'otherwise'],
    ],
  )
})

const failedRun = (
  stepType = 'agent',
  limits: { [key: string]: unknown } = { minutes: 30, usd: 5, turns: null },
) => ({
  state: 'failed',
  cancelled_by: null as string | null,
  // As a Run is read: the Run it is a Child of, and its Child Runs.
  parent: null as { run_id: number; state: string } | null,
  children: [] as { run_id: number }[],
  superseded: false,
  steps: [
    { key: 'triage', type: 'agent', state: 'succeeded', failure_message: null, attempts: [] },
    {
      key: 'implement',
      type: stepType,
      state: 'failed',
      failure_reason: 'spend_limit',
      failure_message: 'The step reached its spend limit.',
      attempts: [
        { number: 1, limits } as { number: number; limits: typeof limits; agent?: string },
        { number: 2, limits },
      ],
    },
  ],
})

test('a Failed Run pins the reason, the Step to retry from and its limits', () => {
  const dock = failureDock(failedRun())
  assert.equal(dock?.stepKey, 'implement')
  assert.equal(dock?.reason, 'The step reached its spend limit.')
  assert.deepEqual(dock?.fields, { minutes: '30', usd: '5', turns: '', tokens: '' })
  assert.deepEqual(dock?.names, ['minutes', 'usd', 'turns'])
})

test('a Failed Run whose Combine step conflicted pins the branches and files in its reason', () => {
  const run = failedRun('combine')
  const message =
    'The Child Runs\' branches do not merge: nothing was changed. ' +
    'Merging cdeck/2-a onto cdeck/1-parent conflicts in: a.txt, b/c.txt.'
  Object.assign(run.steps[1], { failure_reason: 'combine_conflict', failure_message: message })
  const dock = failureDock(run)
  assert.equal(dock?.stepKey, 'implement')
  assert.equal(dock?.reason, message)
})

test('a Run that did not fail has no dock, and a Step with no Attempt has no limits to raise', () => {
  assert.equal(failureDock({ ...failedRun(), state: 'running' }), null)
  const run = failedRun('issue')
  run.steps[1].attempts = []
  assert.deepEqual(failureDock(run)?.fields, { minutes: '', usd: '', turns: '', tokens: '' })
})

const cancelledRun = (by: string | null = 'user') => {
  const run = failedRun()
  run.steps[1] = { ...run.steps[1], state: 'cancelled', failure_reason: '', failure_message: '' }
  return { ...run, state: 'cancelled', cancelled_by: by }
}

test('a Cancelled Run pins who cancelled it, the Step to retry from and its limits', () => {
  const dock = failureDock(cancelledRun())
  assert.equal(dock?.outcome, 'Cancelled')
  assert.equal(dock?.stepKey, 'implement')
  assert.equal(dock?.reason, 'Cancelled by you.')
  assert.deepEqual(dock?.fields, { minutes: '30', usd: '5', turns: '', tokens: '' })
  assert.equal(dock?.planLimitReset, null)
  assert.match(String(failureDock(cancelledRun('task_done'))?.reason), /Done/)
  assert.equal(failureDock(failedRun())?.outcome, 'Failed')
})

test('a Run cancelled at a Gate has no limits to raise, and no Cancelled Run is offered Accept', () => {
  const run = cancelledRun()
  run.steps[1] = { ...run.steps[1], type: 'gate', attempts: [] }
  assert.deepEqual(failureDock(run)?.fields, { minutes: '', usd: '', turns: '', tokens: '' })
  const changed = cancelledRun()
  const ref_changes = [{ ref: 'refs/tags/v1', old: null, new: 'abc' }]
  changed.steps[1] = { ...changed.steps[1], failure_reason: 'refs_changed', ref_changes } as never
  assert.equal(acceptOffer(changed), null)
})

test('a Cancelled Parent Run and a Cancelled Child Run have no dock; a Failed one has', () => {
  const link = { run_id: 7, state: 'running' }
  assert.equal(failureDock({ ...cancelledRun(), children: [link] }), null) // at a Step before its Join
  // A Parent Cancelled at a Step after its Join is retried from it; one At a Join is not.
  const after = cancelledRun()
  after.steps = [
    { key: 'wait', type: 'join', state: 'succeeded', failure_message: null, attempts: [] },
    ...after.steps,
  ]
  assert.equal(failureDock({ ...after, children: [link] })?.outcome, 'Cancelled')
  const atJoin = cancelledRun()
  atJoin.steps = [{ key: 'wait', type: 'join', state: 'cancelled', failure_message: null, attempts: [] }]
  assert.equal(failureDock({ ...atJoin, children: [link] }), null)
  for (const by of ['user', 'blocker_cancelled']) {
    assert.equal(failureDock({ ...cancelledRun(by), parent: link }), null)
  }
  assert.equal(failureDock({ ...failedRun(), parent: link })?.outcome, 'Failed')
  assert.equal(failureDock({ ...failedRun(), children: [link] })?.outcome, 'Failed')
  assert.equal(failureDock(cancelledRun())?.outcome, 'Cancelled')
  // An older Cancelled Run, with a later Run of its Task, has no dock; so has a Failed one.
  assert.equal(failureDock({ ...cancelledRun(), superseded: true }), null)
  assert.equal(failureDock({ ...failedRun(), superseded: true }), null)
  assert.equal(failureDock({ ...failedRun(), superseded: false })?.outcome, 'Failed')
  // A Merge step Cancelled once its merge was made has no dock; one that merged nothing has.
  const merge = cancelledRun()
  const base = merge.steps[1]
  merge.steps[1] = { ...base, type: 'merge', output: { merge_commit: 'a'.repeat(40) } } as never
  assert.equal(failureDock(merge), null)
  merge.steps[1] = { ...base, type: 'merge', output: { merge_commit: null } } as never
  assert.equal(failureDock(merge), null) // recorded without a commit
  merge.steps[1] = { ...base, type: 'merge', output: { pull_request: 'u' } } as never
  assert.equal(failureDock(merge)?.outcome, 'Cancelled')
  // Cancelled at the Gate cdeck adds for a Track change: Dispatch again.
  const track = cancelledRun()
  track.steps[1] = { ...track.steps[1], type: 'gate', key: 'cdeck:track', attempts: [] }
  assert.equal(failureDock(track), null)
  // Cancelled At a Join whose Child Runs are gone with their Tasks.
  const join = cancelledRun()
  join.steps[1] = { ...join.steps[1], type: 'join', attempts: [] }
  assert.equal(failureDock(join), null)
})

test('a Cancelled Run with no Step that ended with it has no dock', () => {
  const run = { ...cancelledRun('blocker_dropped'), steps: [] }
  assert.equal(failureDock(run), null)
})

test('limits left as they were are not sent, and raised ones are', () => {
  const current = { minutes: 30, usd: 5, turns: null }
  assert.deepEqual(limitsToSend({ minutes: '30', usd: '5', turns: '', tokens: '' }, current), { limits: {} })
  assert.deepEqual(limitsToSend({ minutes: '60', usd: '7.5', turns: '40', tokens: '' }, current), {
    limits: { minutes: 60, usd: 7.5, turns: 40 },
  })
})

test('a Failed Codex step offers minutes and tokens to raise, and sends tokens as a whole number', () => {
  const run = failedRun()
  Object.assign(run.steps[1], { failure_reason: 'token_limit' })
  const limits = { minutes: 30, tokens: 2000000 }
  run.steps[1].attempts = [{ number: 1, agent: 'codex', limits }]
  const dock = failureDock(run)
  assert.deepEqual(dock?.names, ['minutes', 'tokens'])
  assert.deepEqual(dock?.fields, { minutes: '30', usd: '', turns: '', tokens: '2000000' })
  const edited = { ...dock!.fields, tokens: '5000000' }
  assert.deepEqual(limitsToSend(edited, limits), { limits: { tokens: 5000000 } })
  assert.match(String(limitsToSend({ ...edited, tokens: '1.5' }, limits).error), /tokens.*whole/)
})

test('a limit that is not a positive number, or turns that are not whole, are refused', () => {
  const current = { minutes: 30, usd: 5, turns: null }
  assert.match(String(limitsToSend({ minutes: '0', usd: '5', turns: '', tokens: '' }, current).error), /minutes/)
  assert.match(String(limitsToSend({ minutes: '30', usd: 'lots', turns: '', tokens: '' }, current).error), /usd/i)
  assert.match(String(limitsToSend({ minutes: '30', usd: '5', turns: '2.5', tokens: '' }, current).error), /turns/)
})

const reading = (five: number, seven: number, resets = '2027-01-15T08:00:00+00:00') => ({
  five_hour: { utilization: five, resets_at: resets },
  seven_day: { utilization: seven, resets_at: resets },
})

test('tokens are shown as the Agent counted them, and none given are said to be unknown', () => {
  const none = { cost_usd: null, turns: null, duration_ms: null, limits: {}, tokens: null }
  const figures = attemptFigures({ ...none, tokens: { input: 1200, output: 30, cache_read: 5 } })
  assert.equal(figures.tokens, '1,200 in · 30 out · 5 cache read')
  assert.equal(attemptFigures(none).tokens, 'tokens unknown')
})

test('the Plan limit readings show the change over an Attempt, said not to be its own use', () => {
  const lines = planLimitLines({ start: reading(0.4, 0.1), end: reading(0.45, 0.12) })
  assert.deepEqual(lines, [
    '5-hour limit: 40% at the start, 45% at the end',
    'Weekly limit: 10% at the start, 12% at the end',
    'Your Sessions draw on these limits too, so the change is not only this Attempt.',
  ])
})

test('a Plan limit reading with only an end, or one in percent, or none, is told as it is', () => {
  assert.deepEqual(planLimitLines({ start: null, end: reading(55, 3) }).slice(0, 2), [
    '5-hour limit: 55% at the end',
    'Weekly limit: 3% at the end',
  ])
  assert.deepEqual(planLimitLines(null), [])
  assert.deepEqual(planLimitLines({ start: null, end: { status: 'rejected' } }), [])
})

test('a Run stopped by a Plan limit pins when the limit resets, and is retried like any other', () => {
  const run = failedRun()
  run.steps[1].failure_reason = 'stopped_by_plan_limit'
  run.steps[1].failure_message = 'It resets at 2027-01-15T08:00:00+00:00.'
  run.steps[1].attempts = [
    { number: 1, limits: { minutes: 30 }, reset: '2027-01-15T08:00:00+00:00' } as never,
  ]
  const dock = failureDock(run)
  assert.match(String(dock?.reason), /^Stopped by Plan limit\. The limit resets /)
  assert.equal(dock?.planLimitReset, '2027-01-15T08:00:00+00:00')
  assert.equal(dock?.stepKey, 'implement')
  assert.equal(failureDock(failedRun())?.planLimitReset, null)
})

const gated = {
  state: 'at_gate',
  gate: { step_key: 'ask', message: 'Post it?', answers: ['go', 'no'] },
}

test('a Run At a Gate pins its message and answers, and no other Run pins a Gate', () => {
  assert.deepEqual(gateDock(gated), {
    stepKey: 'ask',
    message: 'Post it?',
    answers: ['go', 'no'],
    effects: [],
    about: null,
    delegations: [],
    trackChange: null,
    resolutions: null,
  })
  assert.equal(gateDock({ state: 'running', gate: null }), null)
  assert.equal(gateDock({ state: 'at_gate', gate: null }), null)
  assert.equal(gateDock({ state: 'completed', gate: gated.gate }), null)
})

test('the Gate for a Track change shows the old and new Track, the reason and the Workflow', () => {
  const dock = gateDock({
    state: 'at_gate',
    gate: {
      step_key: 'cdeck:track',
      message: 'Move the Task?',
      answers: ['go', 'no'],
      track_change: {
        from_track: 'trivial',
        to_track: 'large',
        reason: '{{ issue }} <b>big</b>',
        workflow_name: 'Breakdown',
      },
    },
  })

  assert.deepEqual(dock?.trackChange, {
    change: 'trivial → large',
    reason: '{{ issue }} <b>big</b>',
    workflow: 'Breakdown',
  })
  assert.deepEqual(dock?.answers, ['go', 'no'])
})

test('a Track change from untriaged with no usable Workflow says so', () => {
  const view = trackChangeView({
    from_track: null,
    to_track: 'small',
    reason: 'x',
    workflow_name: null,
  })

  assert.equal(view.change, 'untriaged → small')
  assert.equal(view.workflow, 'none: no Workflow can run for it')
})

test('an Answer is one of the Gate answers, and its note is optional and trimmed', () => {
  const answers = ['go', 'no']
  assert.deepEqual(answerToSend('go', '  with care ', answers), { answer: 'go', note: 'with care' })
  assert.deepEqual(answerToSend('no', '   ', answers), { answer: 'no', note: null })
  assert.deepEqual(answerToSend('maybe', '', answers), { error: 'Pick one of the answers.' })
  assert.deepEqual(answerToSend(null, '', answers), { error: 'Pick one of the answers.' })
})

const askingRun = {
  state: 'asking',
  asking: {
    step_key: 'triage',
    attempt_id: 4,
    questions: 'What version?\nWhich system?',
    carry_on_fails: false,
  },
}

test('an Asking Run pins its questions with their line breaks, and no other Run does', () => {
  assert.deepEqual(askingDock(askingRun), {
    stepKey: 'triage',
    attemptId: 4,
    questions: 'What version?\nWhich system?',
    carryOnFails: false,
  })
  assert.equal(askingDock({ state: 'running', asking: null }), null)
  assert.equal(askingDock({ state: 'asking', asking: null }), null)
  assert.equal(askingDock({ state: 'completed', asking: askingRun.asking }), null)
})

test('an Answer to questions names their round, and there is none to send while empty', () => {
  const dock = askingDock(askingRun)!
  assert.deepEqual(answerReply(dock, '  Version 2.\nLinux. '), {
    attempt_id: 4,
    choice: 'answer',
    text: 'Version 2.\nLinux.',
  })
  assert.equal(answerReply(dock, ''), null)
  assert.equal(answerReply(dock, '  \n '), null)
})

test('an Attempt that asked has its round, with the Answer once there is one', () => {
  assert.deepEqual(attemptRound({ questions: 'What version?', answer: 'Version 2.' }), {
    questions: 'What version?',
    answer: 'Version 2.',
  })
  assert.deepEqual(attemptRound({ questions: 'What version?', answer: null }), {
    questions: 'What version?',
    answer: null,
  })
  assert.equal(attemptRound({ questions: null, answer: null }), null)
})

test('a Step whose Answer began no Attempt has no limit fields: Retry takes the file’s', () => {
  const run = failedRun()
  run.steps[1].attempts = [
    { number: 1, limits: { minutes: 30, usd: 9 }, answer: 'Version 2.' } as never,
  ]
  assert.deepEqual(failureDock(run)?.fields, { minutes: '', usd: '', turns: '', tokens: '' })
})

test('Go with recommended names the round, with whatever was typed and no need for any', () => {
  const dock = askingDock(askingRun)!
  assert.deepEqual(recommendedReply(dock, ''), { attempt_id: 4, choice: 'recommended' })
  assert.deepEqual(recommendedReply(dock, '  \n '), { attempt_id: 4, choice: 'recommended' })
  assert.deepEqual(recommendedReply(dock, ' Not on Windows. '), {
    attempt_id: 4,
    choice: 'recommended',
    text: 'Not on Windows.',
  })
})

test('Go with recommended takes less text than an Answer, as the phrase counts too', () => {
  const dock = askingDock(askingRun)!
  const room = 10_000 - 'Go with recommended\n\n'.length
  assert.notEqual(recommendedReply(dock, 'a'.repeat(room)), null)
  assert.equal(recommendedReply(dock, 'a'.repeat(room + 1)), null)
})

test('a disabled Go with recommended says why, and only when it is the length', () => {
  const room = 10_000 - 'Go with recommended\n\n'.length
  assert.equal(recommendedBlocked(askingDock(askingRun)!, ''), null)
  assert.equal(recommendedBlocked(askingDock(askingRun)!, 'a'.repeat(room)), null)
  assert.equal(
    recommendedBlocked(askingDock(askingRun)!, 'a'.repeat(room + 1)),
    `To go with recommended, your text can be at most ${room.toLocaleString('en-US')} characters, as the phrase counts too.`,
  )
})

const refusal = { message: 'These questions have been dealt with.' }

test('there is no refusal to show while no reply was refused', () => {
  assert.equal(refusedReply(askingDock(askingRun), { error: null }, {}), null)
  assert.equal(refusedReply(null, { error: null, variables: { attempt_id: 4 } }, {}), null)
})

test('a refused reply whose round is still on screen leaves the text in its box', () => {
  const reply = { error: refusal, variables: { attempt_id: 4 } }
  assert.deepEqual(refusedReply(askingDock(askingRun), reply, { 4: 'Version 2.' }), {
    message: refusal.message,
    kept: null,
  })
})

test('a refused reply keeps what was typed once its round is gone from the screen', () => {
  const reply = { error: refusal, variables: { attempt_id: 3 } }
  const kept = { message: refusal.message, kept: 'Version 2.' }
  // The Run is no longer Asking, or is Asking new questions.
  assert.deepEqual(refusedReply(null, reply, { 3: 'Version 2.' }), kept)
  assert.deepEqual(refusedReply(askingDock(askingRun), reply, { 3: 'Version 2.' }), kept)
  assert.deepEqual(refusedReply(null, reply, { 3: '  ' }), { message: refusal.message, kept: null })
  assert.deepEqual(refusedReply(null, reply, {}), { message: refusal.message, kept: null })
})

test('carrying on without answering names the round and sends no text', () => {
  assert.deepEqual(carryOnReply(askingDock(askingRun)!), { attempt_id: 4, choice: 'carry_on' })
})

test('the page says at the button that carrying on fails a Combine step, and only there', () => {
  const combining = { ...askingRun, asking: { ...askingRun.asking, carry_on_fails: true } }
  assert.match(carryOnWarning(askingDock(combining)!) ?? '', /fails this step.*branch goes back/)
  assert.equal(carryOnWarning(askingDock(askingRun)!), null)
})

test('an Asking Run is unfinished, named so, and not told of as the last Run', () => {
  assert.equal(isUnfinished('asking'), true)
  assert.equal(canResumeAttempt('asking', { conversation_id: 'abc' }), false)
  assert.equal(runStateLabel('asking'), 'Asking')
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

const refsFailedRun = () => {
  const run = failedRun()
  const step = run.steps[1] as { [key: string]: unknown }
  step.failure_reason = 'refs_changed'
  step.can_accept = true
  step.ref_changes = [
    { ref: 'refs/heads/main', old: 'aaaaaaaa11112222', new: 'bbbbbbbb33334444' },
    { ref: 'refs/tags/v2', old: null, new: 'cccccccc55556666' },
    { ref: 'refs/heads/old', old: 'dddddddd77778888', new: null },
  ]
  return run
}

test('Accept is offered for a Step that failed because branches or tags changed, listing each ref', () => {
  const offer = acceptOffer(refsFailedRun())
  assert.equal(offer?.stepKey, 'implement')
  assert.deepEqual(
    offer?.changes.map((c) => [c.ref, c.kind, c.old, c.new]),
    [
      ['refs/heads/main', 'moved', 'aaaaaaaa11112222', 'bbbbbbbb33334444'],
      ['refs/tags/v2', 'created', null, 'cccccccc55556666'],
      ['refs/heads/old', 'deleted', 'dddddddd77778888', null],
    ],
  )
})

test('Accept is not offered for any other failure, a Run that did not fail or an empty list', () => {
  assert.equal(acceptOffer(failedRun()), null)
  const nested = refsFailedRun()
  ;(nested.steps[1] as { [key: string]: unknown }).failure_reason = 'nested_configuration_changed'
  assert.equal(acceptOffer(nested), null)
  assert.equal(acceptOffer({ ...refsFailedRun(), state: 'running' }), null)
  const empty = refsFailedRun()
  ;(empty.steps[1] as { [key: string]: unknown }).ref_changes = []
  assert.equal(acceptOffer(empty), null)
})

test('the review notice is shown once a Run reached a step that changes files', () => {
  assert.match(String(reviewNotice({ reached_file_changing_step: true })), /stranger's pull request/)
  assert.equal(reviewNotice({ reached_file_changing_step: false }), null)
})

test('an Attempt can be Resumed only once its Run has ended', () => {
  const attempt = { backend: null, conversation_id: 'abc' }
  for (const state of ['queued', 'running', 'at_gate']) {
    assert.equal(canResumeAttempt(state, attempt), false)
  }
  for (const state of ['completed', 'failed', 'cancelled']) {
    assert.equal(canResumeAttempt(state, attempt), true)
  }
})

test('the confirmation names the Task and the Attempt', () => {
  const text = resumeConfirmation('Fix it', 2, 'Codex')
  assert.match(text, /Attempt 2/)
  assert.match(text, /"Fix it"/)
})

test('the confirmation names the Agent that opens, not Claude Code by default', () => {
  assert.match(resumeConfirmation('Fix it', 1, 'Codex'), /Codex opens in its directory/)
  assert.doesNotMatch(resumeConfirmation('Fix it', 1, 'Codex'), /Claude Code/)
})

test('an Attempt with no conversation id offers no Resume', () => {
  assert.equal(canResumeAttempt('completed', { backend: null, conversation_id: null }), false)
  assert.equal(canResumeAttempt('completed', { backend: 'ollama', conversation_id: 'x' }), false)
  assert.equal(canResumeAttempt('running', { backend: null, conversation_id: 'x' }), false)
  assert.equal(canResumeAttempt('completed', { backend: null, conversation_id: 'x' }), true)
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

test('a Gate that a Delegate step names shows the child Workflow and the list it begins on', () => {
  const dock = gateDock({
    state: 'at_gate',
    gate: {
      step_key: 'ok',
      message: 'Go?',
      answers: ['go'],
      delegations: [
        {
          workflow_name: 'Implement',
          items: [
            { title: 'One', body: 'First.' },
            { title: 'Two', body: '' },
          ],
          problem: null,
        },
      ],
    },
  })

  assert.equal(dock?.delegations.length, 1)
  assert.match(
    dock?.delegations[0].heading ?? '',
    /Child Run of Implement on each of the 2 Child Tasks/,
  )
  assert.deepEqual(dock?.delegations[0].items[0], {
    title: 'One',
    body: 'First.',
  })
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

test('a Child Run cancelled with its Parent says so and points to the Parent, with no dock', () => {
  const child = { state: 'cancelled', cancelled_by: 'parent_cancelled', parent: { run_id: 7, state: 'cancelled' } }
  assert.equal(
    cancelledNote(child),
    'Cancelled because its Parent Run was Cancelled. Retry the Parent Run to carry it on.',
  )
  assert.equal(cancelledWithParent(child), 7)
  assert.equal(cancelledWithParent({ ...child, cancelled_by: 'user' }), null)
  assert.equal(failureDock({ ...cancelledRun('parent_cancelled'), parent: { run_id: 7, state: 'cancelled' } } as never), null)
})

test('a Failed Child Run whose Parent was Cancelled has no Retry and points to the Parent', () => {
  const child = {
    ...cancelledRun('user'),
    state: 'failed',
    parent: { run_id: 7, state: 'cancelled' },
  }
  assert.equal(failureDock(child as never), null)
  assert.equal(cancelledWithParent(child), 7)
  assert.match(cancelledNote(child) ?? '', /Parent Run was Cancelled\. Retry the Parent Run/)
  const waiting = { ...child, parent: { run_id: 7, state: 'running' } }
  assert.equal(cancelledWithParent(waiting), null)
  assert.equal(cancelledNote(waiting), null)
})

test('a Failed Child Run whose Parent Failed or Completed has no Retry and points to the Parent', () => {
  for (const parentState of ['failed', 'completed']) {
    const child = { ...failedRun(), parent: { run_id: 7, state: parentState } }
    assert.equal(failureDock(child as never), null)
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

test('the composer shows only while the Attempt can be steered and no message is Pending', () => {
  assert.equal(steeringComposer({ can_steer: true, steering: null }), true)
  assert.equal(steeringComposer({ can_steer: true, steering: 'delivered' }), true)
  assert.equal(steeringComposer({ can_steer: true, steering: 'pending' }), false)
  assert.equal(steeringComposer({ can_steer: false, steering: null }), false)
  assert.equal(steeringComposer({ can_steer: false, steering: 'delivered' }), false)
})

test('a Steering message is refused before sending when empty or over the limit', () => {
  assert.equal(steeringProblem('Use the helper'), null)
  assert.equal(steeringProblem('x'.repeat(STEERING_LIMIT)), null)
  assert.equal(steeringProblem(`  ${'x'.repeat(STEERING_LIMIT)}  `), null)
  assert.equal(steeringProblem('  \n'), 'Write a message to send.')
  assert.equal(
    steeringProblem('x'.repeat(STEERING_LIMIT + 1)),
    'A Steering message can have at most 2000 characters; this one has 2001.',
  )
})

test('a Steering message shows in line with the activity, Pending until it is Delivered', () => {
  const at = (n: number) => `2026-01-01T00:00:0${n}Z`
  const time = (utc: string) => `at ${utc.slice(17, 19)}`
  const events = [
    { kind: 'text', text: 'Looking.', at: at(0) },
    { kind: 'steering_sent', id: 'a', text: 'Use the helper', at: at(1) },
    { kind: 'steering_delivered', id: 'a', text: 'Use the helper', at: at(2) },
    { kind: 'steering_sent', id: 'b', text: 'And the schema', at: at(3) },
    { kind: 'user_message', id: 'b', at: at(3) },
  ]

  assert.deepEqual(logLines(events, time), [
    { kind: 'text', text: 'Looking.' },
    { kind: 'steering', text: 'You: Use the helper', time: 'at 01', state: 'Delivered' },
    { kind: 'steering', text: 'You: And the schema', time: 'at 03', state: 'Pending' },
  ])
})

test('a Steering message the step ended without taking in shows as Not delivered', () => {
  const at = (n: number) => `2026-01-01T00:00:0${n}Z`
  const time = (utc: string) => `at ${utc.slice(17, 19)}`
  const events = [
    { kind: 'steering_sent', id: 'a', text: 'Use the helper', at: at(1) },
    { kind: 'steering_not_delivered', id: 'a', text: 'Use the helper', at: at(2) },
    { kind: 'steering_not_delivered', id: 'b', text: 'Too late', at: at(3) },
  ]

  assert.deepEqual(logLines(events, time), [
    { kind: 'steering', text: 'You: Use the helper', time: 'at 01', state: 'Not delivered' },
    { kind: 'steering', text: 'You: Too late', time: 'at 03', state: 'Not delivered' },
  ])
})

test('the composer does not show on an Attempt whose latest message was Not delivered', () => {
  assert.equal(steeringComposer({ can_steer: false, steering: 'not_delivered' }), false)
})

test('on an Attempt that has ended, a message with no closing event shows as Not delivered', () => {
  const sent = { kind: 'steering_sent', id: 'a', text: 'Use the helper', at: '2026-01-01T00:00:01Z' }
  const time = () => 'then'

  assert.equal(logLines([sent], time)[0].state, 'Pending')
  assert.equal(logLines([sent], time, true)[0].state, 'Not delivered')
})

test('a message the Agent took in stays Delivered on an Attempt that has ended', () => {
  const events = [
    { kind: 'steering_sent', id: 'a', text: 'Hi', at: '2026-01-01T00:00:01Z' },
    { kind: 'steering_delivered', id: 'a', text: 'Hi', at: '2026-01-01T00:00:02Z' },
  ]

  assert.equal(logLines(events, () => '', true)[0].state, 'Delivered')
})

test('the Run page reads quickly only while a running Attempt has a Pending message', () => {
  const run = (state: string, steering: string | null) => ({
    steps: [{ attempts: [{ state, steering }] }],
  })

  assert.equal(steeringPending(run('running', 'pending')), true)
  assert.equal(steeringPending(run('running', 'delivered')), false)
  assert.equal(steeringPending(run('running', null)), false)
  assert.equal(steeringPending(run('failed', 'pending')), false)
})

test('a Combine step shows its branch and the Child Tasks it combined', () => {
  const step = {
    type: 'combine',
    output: {
      branch: 'cdeck/7-the-big-one',
      tip: 'abc',
      combined: [
        { index: 0, task_id: 2, run_id: 3, issue_number: 12, title: 'First piece' },
        { index: 1, task_id: 3, run_id: 4, issue_number: 13, title: 'Second piece' },
      ],
    },
  }
  assert.deepEqual(combineView(step), {
    branch: 'cdeck/7-the-big-one',
    combined: ['#12 First piece', '#13 Second piece'],
    leftOut: [],
  })
})

test('a Combine step lists the Cancelled Child Tasks it left out', () => {
  const step = {
    type: 'combine',
    output: {
      branch: 'cdeck/7-the-big-one',
      combined: [{ index: 1, task_id: 3, run_id: 4, issue_number: 13, title: 'Second piece' }],
      left_out: [{ index: 0, task_id: 2, run_id: 3, issue_number: 12, title: 'First piece' }],
    },
  }
  assert.deepEqual(combineView(step)?.leftOut, ['#12 First piece'])
})

test('a Combine step names a Local Child Task by its number', () => {
  const step = {
    type: 'combine',
    output: {
      branch: 'cdeck/7-the-big-one',
      combined: [{ index: 0, task_id: 3, run_id: 4, issue_number: null, title: 'First piece' }],
      left_out: [{ index: 1, task_id: 5, run_id: 6, title: 'Second piece' }],
    },
  }
  assert.deepEqual(combineView(step)?.combined, ['T-3 First piece'])
  assert.deepEqual(combineView(step)?.leftOut, ['T-5 Second piece'])
})

test('only a Combine step with a result has a combined view', () => {
  assert.equal(combineView({ type: 'join', output: { branch: 'x', combined: [] } }), null)
  assert.equal(combineView({ type: 'combine', output: null }), null)
  assert.equal(combineView({ type: 'combine' }), null)
})

test('a Combine step lists the Conflicts an Agent resolved, with the files', () => {
  const entry = { task_id: 3, issue_number: null, title: 'First piece', files: ['a.txt', 'b.txt'] }
  const resolved = [
    { ...entry, other_files: [] },
    { ...entry, issue_number: 13, files: ['c.txt'], other_files: ['d.txt'] },
  ]
  assert.deepEqual(resolvedLines({ type: 'combine', output: { branch: 'b', resolved } }), [
    'T-3 First piece: a.txt, b.txt',
    '#13 First piece: c.txt; also changed d.txt',
  ])
  // A Run from before there were any, a step with no result yet, and any other step.
  assert.deepEqual(resolvedLines({ type: 'combine', output: { branch: 'b' } }), [])
  assert.deepEqual(resolvedLines({ type: 'combine', output: null }), [])
  assert.deepEqual(resolvedLines({ type: 'agent', output: { resolved } }), [])
})

test('the step cdeck adds for a Child Run’s blockers is labelled for what it does', () => {
  assert.equal(stepLabel({ key: 'cdeck:blockers', type: 'blockers' }), 'Merging blockers')
  assert.equal(stepLabel({ key: 'cdeck:blockers:2', type: 'blockers' }), 'Merging blockers')
  assert.equal(stepLabel({ key: 'build', type: 'agent' }), 'agent')
})

test('an Attempt of a Combine step says which merge it is for', () => {
  assert.equal(
    mergeLine({ child_branch: 'cdeck/3-first', files: ['a.txt', 'b.txt'] }),
    'Resolves the Conflict of merging cdeck/3-first, in: a.txt, b.txt',
  )
  assert.equal(mergeLine(null), null)
})

test('a Combine step that failed offers Accept only where it kept what its Agent resolved', () => {
  const run = refsFailedRun()
  const step = run.steps[1] as { [key: string]: unknown }
  step.type = 'combine'
  step.can_accept = false
  assert.equal(acceptOffer(run), null)
  step.can_accept = true
  step.accept_note = 'Accepting puts it back.'
  assert.equal(acceptOffer(run)?.note, 'Accepting puts it back.')
  assert.deepEqual(acceptOffer(run)?.changes.length, 3)
})

test('a Combine step offers the limits of its Agent to raise once one has been at work', () => {
  const run = refsFailedRun()
  ;(run.steps[1] as { [key: string]: unknown }).type = 'combine'
  assert.deepEqual(failureDock(run)?.names, ['minutes', 'usd', 'turns'])
  assert.deepEqual(failureDock(run)?.fields, { minutes: '30', usd: '5', turns: '', tokens: '' })
  run.steps[1].attempts = []
  assert.deepEqual(failureDock(run)?.names, [])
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

test('a Merge step that merged names the Pull request, the short commit and the method', () => {
  const step = {
    type: 'merge',
    output: {
      pull_request: 'https://github.com/o/r/pull/12',
      head: 'aaaaaaaaaaaa',
      merge_commit: '0123456789abcdef',
      method: 'squash',
    },
  }
  assert.deepEqual(mergeView(step), {
    pullRequest: 'https://github.com/o/r/pull/12',
    commit: '0123456',
    method: 'Squash and merge',
  })
  assert.equal(pullRequestName('https://github.com/o/r/pull/12'), 'Pull request #12')
})

test('a Merge step that merged nothing, and any other step, has no merge view', () => {
  assert.equal(mergeView({ type: 'merge', output: null }), null)
  assert.equal(mergeView({ type: 'merge', output: {} }), null)
  assert.equal(mergeView({ type: 'agent', output: { pull_request: 'x' } }), null)
})

test('a Skipped Merge step with a reason is shown; other Skipped steps stay hidden', () => {
  const steps = [
    { key: 'a', type: 'agent', state: 'skipped', skip_reason: null },
    { key: 'm', type: 'merge', state: 'skipped', skip_reason: 'Let Runs merge without you is off.' },
    { key: 'n', type: 'merge', state: 'skipped', skip_reason: null },
    { key: 'x', type: 'merge', state: 'succeeded', skip_reason: null },
  ]
  assert.deepEqual(
    reachedSteps(steps).map((s) => s.key),
    ['m', 'x'],
  )
})

test('the Dispatch sheet says a Run may merge only when it really may', () => {
  assert.match(mergeApprovalLine({ merges_without_you: true }) ?? '', /without you.*Dispatching it approves/)
  assert.equal(mergeApprovalLine({ merges_without_you: false }), null)
  assert.equal(mergeApprovalLine({}), null)
})

test('a Merge step that waits for checks says so and since when', () => {
  const waiting = {
    type: 'merge',
    state: 'running',
    checks_wait_started_at: '2026-12-17T09:00:00Z',
    output: { pull_request: 'https://github.com/o/r/pull/12', head: 'a', method: 'merge' },
  }
  assert.equal(checksWaitLine(waiting, (utc) => `at ${utc}`), 'waiting for checks since at 2026-12-17T09:00:00Z')
  // It has merged nothing yet, though it holds the Pull request.
  assert.equal(mergeView(waiting), null)
})

test('only a running Merge step with a stored wait waits for checks', () => {
  const started = '2026-12-17T09:00:00Z'
  assert.equal(checksWaitLine({ type: 'merge', state: 'running', checks_wait_started_at: null }), null)
  assert.equal(checksWaitLine({ type: 'merge', state: 'failed', checks_wait_started_at: started }), null)
  assert.equal(checksWaitLine({ type: 'agent', state: 'running', checks_wait_started_at: started }), null)
})

test('a Merge step that waited and merged nothing is not called merged, however it ended', () => {
  const output = { pull_request: 'https://github.com/o/r/pull/24', head: 'abc', method: 'merge' }
  for (const state of ['running', 'failed', 'skipped', 'cancelled']) {
    assert.equal(mergeView({ type: 'merge', state, output }), null)
  }
})

test('a merge GitHub made as its Run was cancelled is still called merged', () => {
  const output = {
    pull_request: 'https://github.com/o/r/pull/24',
    head: 'abc',
    method: 'merge',
    merge_commit: null,
  }
  assert.equal(mergeView({ type: 'merge', state: 'cancelled', output })?.commit, '')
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
  assert.equal(nearTimeLimit(10, 60), true)
  assert.equal(nearTimeLimit(10.5, 60), false)
  assert.equal(nearTimeLimit(6, 30), true)
  assert.equal(nearTimeLimit(7, 30), false)
  assert.equal(runningTime(START, 60, at(50)).near, true)
  assert.equal(runningTime(START, 75, at(50)).near, false) // an extension takes it out of range
})

test('an ended Attempt has no live time and its fold shows the recorded duration', () => {
  const ended = {
    state: 'failed',
    started_at: START,
    cost_usd: null,
    turns: null,
    duration_ms: 3_600_000,
    limits: { minutes: 60 },
  }
  assert.equal(attemptTime(ended, at(90)), null)
  assert.equal(attemptFigures(ended, at(90)).time, '1 h 0 min of 60 min')
  const running = { ...ended, state: 'running', duration_ms: null }
  assert.equal(attemptFigures(running, at(42)).time, '42 min of 60 min')
  assert.equal(attemptFigures(running).time, 'unknown of 60 min')
})

test('more time given is a line of its own in the log, with its time', () => {
  const lines = logLines(
    [{ kind: 'time_limit_extended', at: 'T', minutes: 75, minutes_added: 15 }],
    () => '10:55',
  )
  assert.deepEqual(lines, [
    { kind: 'extended', text: 'You added 15 min · limit now 75 min', time: '10:55' },
  ])
})

test('a Verify round is labelled with its number and the rounds there are', () => {
  assert.equal(attemptLabel({ number: 1, verify_round: null }), 'Attempt 1')
  assert.equal(attemptLabel({ number: 3, verify_round: { number: 2, rounds: 3 } }), 'Verify round 2 of 3')
})

const command = (run: string, exit_code: number | null, more = {}) => ({
  run,
  dir: '.',
  exit_code,
  timed_out: false,
  output: '',
  ...more,
})

test('failed verifying lists each failing command with how it ended and its output', () => {
  const view = verifyView({
    passed: false,
    commands: [
      command('make lint', 0, { output: 'fine' }),
      command('pytest', 1, { dir: 'backend', output: '1 failed\n' }),
      command('npm test', null, { timed_out: true }),
      command('make types', null),
    ],
    uncommitted: [],
  })
  assert.deepEqual(view, {
    passed: false,
    line: 'Verify failed: pytest, npm test, make types',
    commands: [
      { run: 'pytest', ended: 'exit code 1 · in backend', output: '1 failed' },
      { run: 'npm test', ended: 'timed out', output: '' },
      { run: 'make types', ended: 'no exit code', output: '' },
    ],
    uncommitted: [],
  })
})

test('uncommitted files fail verifying too, and are listed', () => {
  const view = verifyView({ passed: false, commands: [command('make', 0)], uncommitted: ['a.txt'] })
  assert.equal(view?.line, 'Verify failed: uncommitted files')
  assert.deepEqual(view?.passed === false && view.uncommitted, ['a.txt'])
  const both = verifyView({ passed: false, commands: [command('make', 2)], uncommitted: ['a.txt'] })
  assert.equal(both?.line, 'Verify failed: make, uncommitted files')
})

test('passed verifying says how many commands passed, and no verifying says nothing', () => {
  const passed = (commands: ReturnType<typeof command>[]) =>
    verifyView({ passed: true, commands, uncommitted: [] })
  assert.deepEqual(passed([command('a', 0), command('b', 0)]), {
    passed: true,
    line: 'Verified: 2 commands passed',
  })
  assert.equal(passed([command('a', 0)])?.line, 'Verified: 1 command passed')
  assert.equal(verifyView(null), null)
  assert.equal(verifyView(undefined), null)
})

test('the Verify failure reasons have words of their own', () => {
  assert.equal(reasonWords('verify_failed'), 'A Verify command failed.')
  assert.equal(reasonWords('verify_unavailable'), 'The Verify commands could not be run in a sandbox.')
  assert.equal(endedBy('verify_failed'), 'A Verify command failed.')
  assert.equal(endedBy('verify_unavailable'), 'The Verify commands could not be run in a sandbox.')
  assert.equal(endedBy('time_limit'), 'Ended by: time limit')

  for (const reason of ['verify_failed', 'verify_unavailable']) {
    const run = failedRun()
    Object.assign(run.steps[1], { failure_reason: reason, failure_message: null })
    assert.equal(failureDock(run)?.reason, reasonWords(reason))
  }
})
