import assert from 'node:assert/strict'
import { test } from 'node:test'
import { placeLabel } from './movePlaces.ts'
import { movePositions } from './stepMove.ts'

const text = `steps:
  - id: a
    type: agent
  - id: c
    type: condition
    value: a.out
    cases:
      x: []
    otherwise: []
  - id: m
    type: agent
  - id: n
    type: notify
    message: "{{ m.out }}"
`

test('each place is named by where it is and the Steps either side', () => {
  const positions = movePositions(text, ['steps', 2], { reads: { n: ['m'] } })
  const labels = positions.map(placeLabel)
  assert.ok(labels.includes('Top level, before a'))
  assert.ok(labels.includes('In c, case x: the only place'))
  assert.ok(labels.includes('In c, otherwise: the only place'))
})

test('a place in a long list says what it stands between', () => {
  const labels = movePositions(text, ['steps', 0], { reads: {} }).map(placeLabel)
  assert.ok(labels.includes('Top level, between c and m'))
  assert.ok(labels.includes('Top level, after n'))
})
