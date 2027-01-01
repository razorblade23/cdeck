import assert from 'node:assert/strict'
import { test } from 'node:test'
import { comingBackSentence } from './comingBack.ts'

const note = (noteId: number, taskId: number) => ({
  note_id: noteId,
  task_id: taskId,
  task_number: taskId + 100,
})

test('a question about a deletion reads as before where no Note comes back', () => {
  assert.equal(comingBackSentence([]), '')
})

test('it names the Notes that come back, with the Task of those on another', () => {
  assert.equal(comingBackSentence([note(3, 1)], 1), ' This makes Note 3 current again.')
  assert.equal(
    comingBackSentence([note(3, 1), note(4, 2), note(5, 2)], 1),
    ' This makes Note 3, Note 4 of T-102 and Note 5 of T-102 current again.',
  )
  assert.equal(comingBackSentence([note(3, 1)]), ' This makes Note 3 of T-101 current again.')
})
