import assert from 'node:assert/strict'
import { test } from 'node:test'
import {
  resumeConfirmation,
  attemptFigures,
  attemptTime,
  attemptRound,
  attemptRanWith,
  attemptLabel,
  verifyView,
  reasonWords,
  endedBy,
  logLines,
  logPollMs,
  steeringPending,
  steeringComposer,
  steeringProblem,
  STEERING_LIMIT,
  planLimitLines,
} from './attemptLines.ts'
import { FAST_POLL_MS, SLOW_POLL_MS } from '../polling.ts'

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

test('log events read as one line each, saying what kind they are', () => {
  const line = (event: { [key: string]: unknown }) => logLines([event])
  assert.deepEqual(line({ kind: 'text', text: 'Looking.' }), [{ kind: 'text', text: 'Looking.' }])
  assert.deepEqual(line({ kind: 'tool_use', summary: 'Bash ls' }), [
    { kind: 'tool_use', text: 'Bash ls' },
  ])
  assert.deepEqual(line({ kind: 'tool_result', status: 'error' }), [
    { kind: 'tool_result', text: 'The tool failed.' },
  ])
  assert.deepEqual(line({ kind: 'permission_denial', summary: 'Bash gh issue' }), [
    { kind: 'permission_denial', text: 'Denied: Bash gh issue' },
  ])
  assert.equal(line({ kind: 'note', text: 'Claude Code started.' })[0]?.text, 'Claude Code started.')
})

test('a usage reading and an event of a kind not known are left out of the log', () => {
  assert.deepEqual(logLines([{ kind: 'usage', cost_usd: 1 }, { kind: 'from_the_future' }]), [])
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

test('the confirmation names the Task and the Attempt', () => {
  const text = resumeConfirmation('Fix it', 2, 'Codex')
  assert.match(text, /Attempt 2/)
  assert.match(text, /"Fix it"/)
})

test('the confirmation names the Agent that opens, not Claude Code by default', () => {
  assert.match(resumeConfirmation('Fix it', 1, 'Codex'), /Codex opens in its directory/)
  assert.doesNotMatch(resumeConfirmation('Fix it', 1, 'Codex'), /Claude Code/)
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

const START = '2026-12-17T10:00:00'
const at = (minutes: number) => Date.parse(`${START}Z`) + minutes * 60_000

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
  assert.equal(endedBy('out_of_memory'), 'The step ran out of memory.')
})

test('the log of a running Attempt is read often, that of an ended one is not', () => {
  assert.equal(logPollMs('running'), FAST_POLL_MS)
  for (const state of ['succeeded', 'failed', 'cancelled', 'stopped_by_plan_limit']) {
    assert.equal(logPollMs(state), SLOW_POLL_MS)
  }
})

test('an Attempt says what it ran with: the Backend, the model and the Thinking level', () => {
  const ran = (backend: string | null, model: string | null, thinking: string | null) =>
    attemptRanWith({ backend, model, thinking })
  assert.equal(ran(null, 'opus', 'high'), 'opus · Thinking level high')
  assert.equal(ran(null, null, 'low'), 'Thinking level low')
  assert.equal(ran(null, 'sonnet', null), 'sonnet')
  assert.equal(ran('laptop', 'small', null), 'laptop · small')
  assert.equal(ran(null, null, null), null)
})
