import assert from 'node:assert/strict'
import { test } from 'node:test'
import { offersTrackOverride, trackChoices, trackLabel, trackSourceText } from './track.ts'

test('a Task without a Track is shown as untriaged', () => {
  assert.equal(trackLabel({ track: null }), 'untriaged')
})

test('a Task with a Track shows its name', () => {
  assert.equal(trackLabel({ track: 'small' }), 'small')
})

test('the choices are the Tracks as listed, and the Task’s own until they are read', () => {
  const listed = [{ name: 'trivial' }, { name: 'design' }, { name: 'human' }]
  assert.deepEqual(trackChoices(listed, 'trivial'), ['trivial', 'design', 'human'])
  assert.deepEqual(trackChoices(undefined, 'small'), ['small'])
  assert.deepEqual(trackChoices(listed, 'gone'), ['gone', 'trivial', 'design', 'human'])
})

test('nothing is said of where an untriaged Task came from', () => {
  assert.equal(
    trackSourceText({
      track: null,
      track_source: null,
      track_reason: null,
      track_run_id: null,
      track_awaits_dispatch: false,
    }),
    null,
  )
})

test('a Track you set says so, with your reason when there is one', () => {
  const base = {
    track: 'large',
    track_source: 'override',
    track_run_id: null,
    track_awaits_dispatch: false,
  } as const
  assert.equal(
    trackSourceText({ ...base, track_reason: 'Touches the schema' }),
    'Set by you: Touches the schema',
  )
  assert.equal(trackSourceText({ ...base, track_reason: null }), 'Set by you')
})

test('a Track a Run set names the source, the Run and its reason', () => {
  const base = { track: 'small', track_run_id: 7, track_awaits_dispatch: false } as const
  assert.equal(
    trackSourceText({ ...base, track_source: 'triage', track_reason: 'One file' }),
    'Set by triage in Run #7: One file',
  )
  assert.equal(
    trackSourceText({ ...base, track_source: 'escalation', track_reason: null }),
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
      track_source: 'triage',
      track_reason: 'One file',
      track_run_id: 7,
      track_awaits_dispatch: true,
    }),
    'Set by triage in Run #7: One file. Chosen by a local Backend, so it is waiting for your Dispatch (▷ Run)',
  )
})
