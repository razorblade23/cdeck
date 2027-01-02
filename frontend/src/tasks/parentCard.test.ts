import assert from 'node:assert/strict'
import { test } from 'node:test'
import { childPlace, insideMarkers, issueStillOpen, parentNotes, placeName, underParent } from './parentCard.ts'

test('a Task with nothing below it, or nothing going on there, has no markers', () => {
  assert.deepEqual(insideMarkers({ inside: null }), [])
  assert.deepEqual(
    insideMarkers({ inside: { needs_you: 0, live_sessions: 0, runs_in_progress: 0 } }),
    [],
  )
})

test('markers come in the order of what matters, each saying what it means', () => {
  const markers = insideMarkers({
    inside: { needs_you: 2, live_sessions: 1, runs_in_progress: 3 },
  })
  assert.deepEqual(
    markers.map((m) => [m.kind, m.count]),
    [
      ['needs_you', 2],
      ['live_sessions', 1],
      ['runs_in_progress', 3],
    ],
  )
  assert.match(markers[0].meaning, /^2 Tasks inside need you/)
  assert.equal(markers[1].meaning, '1 live Session inside')
  assert.equal(markers[2].meaning, '3 Runs in progress inside')
})

test('an open Child Task is in Open, whatever it is stored as', () => {
  assert.equal(placeName({ column: 'later', parent_id: 4 }), 'Open')
  assert.equal(placeName({ column: 'later', parent_id: null }), 'Later')
  assert.equal(placeName({ column: 'done', parent_id: 4 }), 'Done')
})

test('a Child Task or blocker in Intake is named so', () => {
  assert.equal(placeName({ column: 'intake', parent_id: 4 }), 'Intake')
  assert.equal(placeName({ column: 'intake' }), 'Intake')
})

test('a Card in Now names its parent by number and title, to open it by', () => {
  assert.deepEqual(underParent({ parent_id: 12, parent_number: 12, parent_title: 'The spec' }), {
    id: 12,
    number: 'T-12',
    title: 'The spec',
  })
  assert.equal(underParent({ parent_id: null, parent_number: null, parent_title: null }), null)
})

test('a Parent Task whose Child Tasks are all done says so, and waits to be finished', () => {
  const notes = parentNotes({
    column: 'later',
    child_progress: { done: 3, total: 3 },
    issue_state: null,
  })
  assert.deepEqual(
    notes.map((n) => n.kind),
    ['all_done'],
  )
})

test('a Parent Task whose Issue closed with Child Tasks open says it was not moved', () => {
  const notes = parentNotes({
    column: 'later',
    child_progress: { done: 1, total: 3 },
    issue_state: 'closed',
  })
  assert.deepEqual(
    notes.map((n) => n.kind),
    ['issue_closed'],
  )
})

test('a Parent Task whose Pull request was merged with Child Tasks open says it was not moved', () => {
  const notes = parentNotes({
    column: 'later',
    child_progress: { done: 1, total: 3 },
    issue_state: null,
    merged_pull_request_url: 'https://github.com/o/r/pull/9',
  })
  assert.deepEqual(
    notes.map((n) => n.kind),
    ['pull_request_merged'],
  )
})

test('no note for a Task in Done, with no Child Tasks, or with some still open', () => {
  assert.deepEqual(
    parentNotes({ column: 'done', child_progress: { done: 3, total: 3 }, issue_state: 'closed' }),
    [],
  )
  assert.deepEqual(parentNotes({ column: 'later', child_progress: null, issue_state: 'closed' }), [])
  assert.deepEqual(
    parentNotes({ column: 'later', child_progress: { done: 1, total: 3 }, issue_state: 'open' }),
    [],
  )
})

test('a Linked Task in Done says its Issue is still open, with the link to it', () => {
  const linked = { column: 'done' as const, issue_url: 'https://github.com/o/r/issues/7', issue_number: 7 }
  assert.deepEqual(issueStillOpen({ ...linked, issue_state: 'open' }), {
    number: 7,
    url: 'https://github.com/o/r/issues/7',
  })
  assert.notEqual(issueStillOpen({ ...linked, issue_state: null }), null)
})

test('nothing about an Issue for a Task not in Done, a Local Task or a closed Issue', () => {
  const linked = { issue_url: 'https://github.com/o/r/issues/7', issue_number: 7 }
  assert.equal(issueStillOpen({ ...linked, column: 'later', issue_state: 'open' }), null)
  assert.equal(issueStillOpen({ ...linked, column: 'done', issue_state: 'closed' }), null)
  assert.equal(
    issueStillOpen({ column: 'done', issue_url: null, issue_number: null, issue_state: null }),
    null,
  )
})

test('a Child Task with a Run that is unfinished or Failed says its state, with its tone', () => {
  const says = (latest_run_state: Parameters<typeof childPlace>[0]['latest_run_state']) =>
    childPlace({ column: 'later', latest_run_state }, 1)
  assert.deepEqual(says('queued'), { text: 'Queued', tone: 'quiet' })
  assert.deepEqual(says('running'), { text: 'Running', tone: 'active' })
  assert.deepEqual(says('at_join'), { text: 'At a Join', tone: 'active' })
  assert.deepEqual(says('asking'), { text: 'Has questions', tone: 'gate' })
  assert.deepEqual(says('at_gate'), { text: 'At a Gate', tone: 'gate' })
  assert.deepEqual(says('failed'), { text: 'Failed', tone: 'failed' })
})

// T-1247: its work is not merged yet, so it is still open, but it must not read as not worked on.
test('an open Child Task whose Run Completed says so', () => {
  assert.deepEqual(childPlace({ column: 'later', latest_run_state: 'completed' }, 1), {
    text: 'Completed',
    tone: 'done',
  })
})

test('a Child Task says where it is with no Run to say, and Done whatever its Run', () => {
  for (const latest_run_state of [null, 'cancelled'] as const) {
    assert.deepEqual(childPlace({ column: 'later', latest_run_state }, 1), {
      text: 'Open',
      tone: null,
    })
    assert.equal(childPlace({ column: 'now', latest_run_state }, 1).text, 'Now')
  }
  assert.equal(childPlace({ column: 'now', latest_run_state: 'completed' }, 1).text, 'Now')
  assert.equal(childPlace({ column: 'intake', latest_run_state: 'completed' }, 1).text, 'Intake')
  assert.deepEqual(childPlace({ column: 'done', latest_run_state: 'failed' }, 1), {
    text: 'Done',
    tone: null,
  })
})

test('a Child Task being taken on says so in place of its Run, and with which Parent Task', () => {
  const along = { state: 'taking_on', with_number: 3 } as const
  assert.deepEqual(
    childPlace({ column: 'intake', latest_run_state: 'failed', take_on: along }, 1),
    { text: 'Taking on… with T-3', tone: null, waiting: true },
  )
  const refused = { state: 'not_taken_on', message: 'It is closed.' } as const
  assert.deepEqual(childPlace({ column: 'intake', latest_run_state: null, take_on: refused }, 1), {
    text: 'Intake',
    tone: null,
  })
})
