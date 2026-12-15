import assert from 'node:assert/strict'
import { test } from 'node:test'
import { insideMarkers, placeName, underParent } from './parentCard.ts'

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

test('a Card in Now names its parent', () => {
  assert.equal(underParent({ parent_title: 'The spec' }), 'Under The spec')
  assert.equal(underParent({ parent_title: null }), null)
})
