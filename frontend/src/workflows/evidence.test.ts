import assert from 'node:assert/strict'
import { test } from 'node:test'
import { conflictRows, diffRows, evidenceSections, type EvidenceRun } from './evidence.ts'

const base: EvidenceRun = {
  state: 'completed',
  issue_number: null,
  reached_file_changing_step: true,
  gate: null,
  asking: null,
  steps: [],
}

type Readings = EvidenceRun['steps'][number]['attempts'][number]['plan_limits']

const readings: Readings = { end: { five_hour: { utilization: 0.4 } } }

const agentStep = (summary: unknown, plan_limits: Readings = readings, state = 'succeeded') => ({
  key: 'work',
  type: 'agent',
  state,
  output: summary === undefined ? null : { summary },
  attempts: [{ number: 1, limits: {}, plan_limits }],
})

const kinds = (run: EvidenceRun) => evidenceSections(run).map((s) => s.kind)

test('a finished Run that changed files shows the diff, summary, Plan limits and Pull request', () => {
  const run = { ...base, steps: [agentStep('Fixed it')] }
  assert.deepEqual(kinds(run), ['diff', 'summary', 'plan-limits', 'pull-request'])
  assert.deepEqual(evidenceSections(run)[1], { kind: 'summary', text: 'Fixed it' })
})

test('the summary is that of the latest Agent step, and absent where it gave none', () => {
  const run = { ...base, steps: [agentStep('Old'), agentStep('New')] }
  assert.deepEqual(evidenceSections(run)[1], { kind: 'summary', text: 'New' })
  assert.deepEqual(kinds({ ...base, steps: [agentStep(undefined)] }), [
    'diff',
    'plan-limits',
    'pull-request',
  ])
})

test('Plan limit readings are left out where none was read', () => {
  assert.deepEqual(kinds({ ...base, steps: [agentStep('Done', null)] }), [
    'diff',
    'summary',
    'pull-request',
  ])
})

test('the Plan limit lines are those of the latest Attempt that read any', () => {
  const run = { ...base, steps: [agentStep('a', readings), agentStep('b', null)] }
  const found = evidenceSections(run).find((s) => s.kind === 'plan-limits')
  assert.ok(found && found.kind === 'plan-limits')
  assert.match(found.lines[0], /5-hour limit: 40% at the end/)
})

test('a Run that changed no files has no evidence section', () => {
  assert.deepEqual(kinds({ ...base, reached_file_changing_step: false, steps: [agentStep('x')] }), [])
})

test('a running Agent step that changed files shows the same', () => {
  assert.deepEqual(kinds({ ...base, state: 'running', steps: [agentStep('x', null, 'running')] }), [
    'diff',
    'summary',
    'pull-request',
  ])
})

test('At a Gate shows the Delegate list, the spec and Comments, and Plan limits', () => {
  const run: EvidenceRun = {
    ...base,
    state: 'at_gate',
    issue_number: 7,
    gate: {
      step_key: 'g',
      message: 'Go?',
      answers: ['go'],
      delegations: [{ workflow_name: 'W', items: [{ title: 't', body: 'b' }], problem: null }],
    },
    steps: [agentStep('x')],
  }
  assert.deepEqual(kinds(run), ['delegations', 'issue', 'plan-limits'])
})

test('At a Gate for a Track change shows the change in place of a Delegate list', () => {
  const run: EvidenceRun = {
    ...base,
    state: 'at_gate',
    gate: {
      step_key: 'g',
      message: 'Go?',
      answers: ['go'],
      track_change: { from_track: null, to_track: 'dev', reason: 'r', workflow_name: 'W' },
    },
  }
  assert.deepEqual(evidenceSections(run)[0], {
    kind: 'track-change',
    view: {
      change: 'untriaged → dev',
      before: 'untriaged',
      after: 'not recorded',
      rule: 'dev',
      reason: 'r',
      workflow: 'W',
    },
  })
})

test('the spec is offered only for a Linked Task', () => {
  const gate = { step_key: 'g', message: 'Go?', answers: ['go'] }
  assert.deepEqual(kinds({ ...base, state: 'at_gate', gate }), [])
  assert.deepEqual(kinds({ ...base, state: 'at_gate', gate, issue_number: 3 }), ['issue'])
})

test('Asking shows the questions and the Issue text', () => {
  const run: EvidenceRun = {
    ...base,
    state: 'asking',
    issue_number: 2,
    asking: { step_key: 'a', attempt_id: 1, questions: 'Which?', carry_on_fails: false },
  }
  assert.deepEqual(evidenceSections(run), [
    { kind: 'questions', text: 'Which?' },
    { kind: 'issue' },
  ])
})

test('Failed shows the reason and the limits, and no CI checks or criteria', () => {
  const run: EvidenceRun = {
    ...base,
    state: 'failed',
    steps: [
      {
        key: 'work',
        type: 'agent',
        state: 'failed',
        failure_message: 'It broke',
        attempts: [{ number: 1, agent: 'claude', limits: { minutes: 30, usd: 5 } }],
      },
    ],
  }
  const sections = evidenceSections(run)
  assert.deepEqual(sections, [
    { kind: 'failure', reason: 'It broke' },
    { kind: 'limits', text: 'minutes 30 · usd 5' },
  ])
  assert.ok(!kinds(run).some((k) => /ci|criteri/i.test(k)))
})

test('a Failed Combine step whose Agent was at work shows its reason and the limits to raise', () => {
  const run: EvidenceRun = {
    ...base,
    state: 'failed',
    steps: [
      {
        key: 'combine',
        type: 'combine',
        state: 'failed',
        failure_message: 'The Agent left conflict markers.',
        attempts: [{ number: 1, agent: 'claude-code', limits: { minutes: 30 } }],
      },
    ],
  }
  assert.deepEqual(evidenceSections(run), [
    { kind: 'failure', reason: 'The Agent left conflict markers.' },
    { kind: 'limits', text: 'minutes 30' },
  ])
})

const failedStep = (key: string, message: string, limits = { minutes: 30 }) => ({
  key,
  type: 'agent',
  state: 'failed',
  failure_message: message,
  attempts: [{ number: 1, agent: 'claude', limits }],
})

test('a Failed Run shows why and its limits whether or not a Retry is on offer', () => {
  // A superseded Run, and a Failed Child whose Parent has ended, have no Retry: the evidence stays.
  const run: EvidenceRun = { ...base, state: 'failed', steps: [failedStep('work', 'It broke')] }
  assert.deepEqual(evidenceSections(run), [
    { kind: 'failure', reason: 'It broke' },
    { kind: 'limits', text: 'minutes 30' },
  ])
})

test('a Failed Run with a retried Blockers step shows the reason of the later step', () => {
  const run: EvidenceRun = {
    ...base,
    state: 'failed',
    steps: [
      failedStep('cdeck:blockers', 'First try', { minutes: 10 }),
      failedStep('cdeck:blockers:2', 'Second try', { minutes: 20 }),
    ],
  }
  assert.deepEqual(evidenceSections(run), [
    { kind: 'failure', reason: 'Second try' },
    { kind: 'limits', text: 'minutes 20' },
  ])
})

test('a Cancelled Run that changed files keeps its diff: its reason is in the dock', () => {
  const run: EvidenceRun = {
    ...base,
    state: 'cancelled',
    reached_file_changing_step: true,
    steps: [{ key: 'work', type: 'agent', state: 'cancelled', attempts: [] }],
  }
  assert.ok(kinds(run).includes('diff'))
  assert.ok(!kinds(run).includes('failure'))
})

test('a queued or cancelled Run with no file changes shows nothing', () => {
  assert.deepEqual(kinds({ ...base, state: 'queued', reached_file_changing_step: false }), [])
})

test('the diff rows give each file with its lines, and the totals', () => {
  assert.deepEqual(
    diffRows({
      files: [
        { path: 'a.py', added: 3, removed: 1 },
        { path: 'b.md', added: 0, removed: 4 },
      ],
      added: 3,
      removed: 5,
      pull_request_url: null,
      conflicts: [],
      conflicts_unchecked: null,
    }),
    {
      files: [
        { path: 'a.py', text: '+3 −1' },
        { path: 'b.md', text: '+0 −4' },
      ],
      total: '2 files changed, +3 −5',
    },
  )
})

test('no files means nothing changed', () => {
  assert.deepEqual(
    diffRows({
      files: [],
      added: 0,
      removed: 0,
      pull_request_url: null,
      conflicts: [],
      conflicts_unchecked: null,
    }),
    { files: [], total: 'No files changed.' },
  )
})

test('each conflicting Task is a line with its files, linked to its latest Run if it has one', () => {
  assert.deepEqual(
    conflictRows({
      conflicts: [
        { task_id: 4, task_number: 4, issue_number: 356, title: 'Records', files: ['a.py', 'b/c.py'], run_id: 9 },
        { task_id: 5, task_number: 5, issue_number: null, title: 'Local', files: ['a.py'], run_id: null },
      ],
      conflicts_unchecked: null,
    }),
    {
      lines: [
        { taskId: 4, runId: 9, text: 'Conflicts with #356 Records', files: ['a.py', 'b/c.py'] },
        { taskId: 5, runId: null, text: 'Conflicts with Local', files: ['a.py'] },
      ],
      unchecked: null,
    },
  )
})

test('no conflicts and no sentence leave nothing to show', () => {
  assert.deepEqual(conflictRows({ conflicts: [], conflicts_unchecked: null }), {
    lines: [],
    unchecked: null,
  })
})

test('the sentence that the check could not be made is kept', () => {
  assert.equal(
    conflictRows({ conflicts: [], conflicts_unchecked: 'Cannot check.' }).unchecked,
    'Cannot check.',
  )
})

test('the summary is kept from an earlier Agent step where a later one gives none', () => {
  const describe = { ...agentStep(undefined), key: 'describe', output: { description: 'Body' } }
  const run = { ...base, steps: [agentStep('Built it'), describe] }
  assert.deepEqual(evidenceSections(run)[1], { kind: 'summary', text: 'Built it' })
})
