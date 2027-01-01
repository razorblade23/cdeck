import assert from 'node:assert/strict'
import { test } from 'node:test'
import { leftOutNoteLine, noteHeading } from './approvedNotes.ts'

test('a Note is headed with its number and Category, a plain one with no Category', () => {
  assert.equal(
    noteHeading({ id: 241, category: 'carry-over', author: 'cdeck' }),
    'Note 241 · Carry-over by cdeck',
  )
  assert.equal(noteHeading({ id: 7, category: null, author: 'user' }), 'Note 7 by you')
})

test('a Superseded Note is one line saying what superseded it and that it is left out', () => {
  assert.equal(
    leftOutNoteLine({ id: 241, category: 'spec', author: 'agent', superseded_by: 'T-99' }),
    'Note 241 · Spec · superseded by T-99 · left out',
  )
})
