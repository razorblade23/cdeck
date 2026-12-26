import assert from 'node:assert/strict'
import { test } from 'node:test'
import type { RunStep } from './api.ts'
import { aRun, aStep } from './fixtures/run.ts'
import {
  acceptOffer,
  branchTaken,
  combineView,
  mergeLine,
  stepLabel,
  mergeView,
  resolvedLines,
  checksWaitLine,
  pullRequestName,
  outlineRows,
  reachedSteps,
  stepsNotReached,
  type OutlineSource,
} from './stepLines.ts'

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

test('no Cancelled Run is offered Accept', () => {
  const ref_changes = [{ ref: 'refs/tags/v1', old: null, new: 'abc' }]
  const changed = { ...refsFailedRun({ state: 'cancelled', ref_changes }), state: 'cancelled' as const }
  assert.equal(acceptOffer(changed), null)
})

/** A Failed Run whose Step `implement` ended on a change of refs, with `step` overriding it. */
const refsFailedRun = (step: Partial<RunStep> = {}) =>
  aRun({
    state: 'failed',
    steps: [
      aStep({ key: 'triage', state: 'succeeded' }),
      aStep({
        key: 'implement',
        state: 'failed',
        failure_reason: 'refs_changed',
        can_accept: true,
        ref_changes: [
          { ref: 'refs/heads/main', old: 'aaaaaaaa11112222', new: 'bbbbbbbb33334444' },
          { ref: 'refs/tags/v2', old: null, new: 'cccccccc55556666' },
          { ref: 'refs/heads/old', old: 'dddddddd77778888', new: null },
        ],
        ...step,
      }),
    ],
  })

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
  assert.equal(acceptOffer(aRun({ state: 'failed', steps: [aStep({ state: 'failed' })] })), null)
  assert.equal(
    acceptOffer(refsFailedRun({ failure_reason: 'nested_configuration_changed' })),
    null,
  )
  assert.equal(acceptOffer({ ...refsFailedRun(), state: 'running' }), null)
  assert.equal(acceptOffer(refsFailedRun({ ref_changes: [] })), null)
})

test('a Combine step shows its branch and the Child Tasks it combined', () => {
  const step = {
    type: 'combine',
    output: {
      branch: 'cdeck/7-the-big-one',
      tip: 'abc',
      combined: [
        { index: 0, task_id: 2, task_number: 2, run_id: 3, issue_number: 12, title: 'First piece' },
        { index: 1, task_id: 3, task_number: 3, run_id: 4, issue_number: 13, title: 'Second piece' },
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
      combined: [{ index: 1, task_id: 3, task_number: 3, run_id: 4, issue_number: 13, title: 'Second piece' }],
      left_out: [{ index: 0, task_id: 2, task_number: 2, run_id: 3, issue_number: 12, title: 'First piece' }],
    },
  }
  assert.deepEqual(combineView(step)?.leftOut, ['#12 First piece'])
})

test('a Combine step names a Local Child Task by its number', () => {
  const step = {
    type: 'combine',
    output: {
      branch: 'cdeck/7-the-big-one',
      combined: [{ index: 0, task_id: 3, task_number: 3, run_id: 4, issue_number: null, title: 'First piece' }],
      left_out: [{ index: 1, task_id: 5, task_number: 5, run_id: 6, title: 'Second piece' }],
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
  const entry = { task_id: 3, task_number: 3, issue_number: null, title: 'First piece', files: ['a.txt', 'b.txt'] }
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
  assert.equal(stepLabel({ key: 'cdeck:resolve', type: 'resolve' }), 'Resolving the Conflict')
  assert.equal(stepLabel({ key: 'cdeck:blockers:2', type: 'blockers' }), 'Merging blockers')
  assert.equal(stepLabel({ key: 'build', type: 'agent' }), 'agent')
})

test('a Condition says the branch it took, the case or otherwise', () => {
  const condition = (overrides = {}) => aStep({ type: 'condition', state: 'succeeded', ...overrides })
  assert.equal(branchTaken(condition({ branch: 'go' })), 'go')
  assert.equal(branchTaken(condition({ took_otherwise: true })), 'otherwise')
  assert.equal(branchTaken(condition({ branch: 'otherwise' })), 'otherwise')
  assert.equal(branchTaken(condition({ took_otherwise: true, pass_number: 2 })), 'otherwise')
  assert.equal(branchTaken(condition({ state: 'skipped' })), null)
  assert.equal(branchTaken(condition({ state: 'failed' })), null)
  assert.equal(branchTaken(aStep()), null)
})

test('an Attempt of a Combine step says which merge it is for', () => {
  assert.equal(
    mergeLine({ child_branch: 'cdeck/3-first', files: ['a.txt', 'b.txt'] }),
    'Resolves the Conflict of merging cdeck/3-first, in: a.txt, b.txt',
  )
  assert.equal(mergeLine(null), null)
})

test('a Combine step that failed offers Accept only where it kept what its Agent resolved', () => {
  assert.equal(acceptOffer(refsFailedRun({ type: 'combine', can_accept: false })), null)
  const kept = refsFailedRun({
    type: 'combine',
    can_accept: true,
    accept_note: 'Accepting puts it back.',
  })
  assert.equal(acceptOffer(kept)?.note, 'Accepting puts it back.')
  assert.deepEqual(acceptOffer(kept)?.changes.length, 3)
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

test('Accept is for the last failed Step, not an earlier one the Run went on past', () => {
  const run = refsFailedRun()
  const earlier = aStep({ key: 'describe', state: 'failed', failure_reason: 'time_limit' })
  assert.equal(acceptOffer({ ...run, steps: [earlier, ...run.steps] })?.stepKey, 'implement')
})
