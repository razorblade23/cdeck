import assert from 'node:assert/strict'
import { test } from 'node:test'
import { notesByTask } from './triggerNotes.ts'

const note = (id: number, task_id: number) => ({ id, task_id })

test('notes are grouped by their Task, in the order given', () => {
  const grouped = notesByTask([note(1, 7), note(2, 9), note(3, 7)])

  assert.deepEqual(grouped.get(7), [note(1, 7), note(3, 7)])
  assert.deepEqual(grouped.get(9), [note(2, 9)])
})

test('a Task without notes has none', () => {
  assert.equal(notesByTask([note(1, 7)]).get(8), undefined)
  assert.equal(notesByTask([]).size, 0)
})
