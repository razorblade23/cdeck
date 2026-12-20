import assert from 'node:assert/strict'
import { test } from 'node:test'
import { assessmentText, offersTrackOverride, trackLabel, trackSourceText } from './track.ts'

test('a Task without a Track is shown as untriaged', () => {
  assert.equal(trackLabel({ track: null }), 'untriaged')
})

test('a Task with a Track shows its name', () => {
  assert.equal(trackLabel({ track: 'small' }), 'small')
})

test('a Task’s Assessment is shown as Kind · Effort · Areas, and nothing while untriaged', () => {
  assert.equal(assessmentText({ kind: null, effort: null, areas: [] }), null)
  assert.equal(assessmentText({ kind: 'technical', effort: 'small', areas: [] }), 'technical · small')
  assert.equal(
    assessmentText({ kind: 'design', effort: 'trivial', areas: ['ui', 'auth'] }),
    'design · trivial · ui, auth',
  )
})

test('nothing is said of where an untriaged Task came from', () => {
  assert.equal(
    trackSourceText({
      track: null,
      assessment_source: null,
      assessment_reason: null,
      assessment_run_id: null,
      track_awaits_dispatch: false,
    }),
    null,
  )
})

test('a Track you set says so, with your reason when there is one', () => {
  const base = {
    track: 'large',
    assessment_source: 'you',
    assessment_run_id: null,
    track_awaits_dispatch: false,
  } as const
  assert.equal(
    trackSourceText({ ...base, assessment_reason: 'Touches the schema' }),
    'Set by you: Touches the schema',
  )
  assert.equal(trackSourceText({ ...base, assessment_reason: null }), 'Set by you')
})

test('a Track a Run set names the source, the Run and its reason', () => {
  const base = { track: 'small', assessment_run_id: 7, track_awaits_dispatch: false } as const
  assert.equal(
    trackSourceText({ ...base, assessment_source: 'triage', assessment_reason: 'One file' }),
    'Set by triage in Run #7: One file',
  )
  assert.equal(
    trackSourceText({ ...base, assessment_source: 'escalation', assessment_reason: null }),
    'Set by escalation in Run #7',
  )
})

test('the override is offered only while the Task has no unfinished Run', () => {
  assert.equal(offersTrackOverride({ has_unfinished_run: false }), true)
  assert.equal(offersTrackOverride({ has_unfinished_run: true }), false)
})

test('a Track a local Backend chose says it waits for your Dispatch', () => {
  assert.equal(
    trackSourceText({
      track: 'small',
      assessment_source: 'triage',
      assessment_reason: 'One file',
      assessment_run_id: 7,
      track_awaits_dispatch: true,
    }),
    'Set by triage in Run #7: One file. Chosen by a local Backend, so it is waiting for your Dispatch (▷ Run)',
  )
})
