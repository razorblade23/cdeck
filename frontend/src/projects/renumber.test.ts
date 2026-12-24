import assert from 'node:assert/strict'
import test from 'node:test'
import { doneSentence, mentionSentence, rangeSentence, textLines } from './renumber.ts'

// The Task with id 7 has the number 1040, and another Task's id is 1040: what is shown is numbers.
const preview = {
  task_count: 3,
  old_first: 1040,
  old_last: 1090,
  new_first: 1,
  new_last: 3,
  mention_count: 3,
  texts: [
    { task_id: 7, task_number: 1040, place: 'text', mentions: [{ old: 1041, new: 2 }] },
    {
      task_id: 1040,
      task_number: 1041,
      place: 'handoff_note',
      mentions: [
        { old: 1040, new: 1 },
        { old: 1090, new: 3 },
      ],
    },
  ],
}

test('says how many Tasks and the old and new range', () => {
  assert.equal(rangeSentence(preview), '3 Tasks, now from T-1040 to T-1090, become T-1 to T-3.')
  assert.equal(
    rangeSentence({ task_count: 1, old_first: 7, old_last: 7, new_first: 1, new_last: 1 }),
    '1 Task, now T-7, becomes T-1.',
  )
  assert.equal(
    rangeSentence({ task_count: 0, old_first: null, old_last: null, new_first: null, new_last: null }),
    null,
  )
})

test('counts the mentions to rewrite', () => {
  assert.equal(mentionSentence(preview), '3 mentions in 2 texts are rewritten.')
  assert.equal(
    mentionSentence({ mention_count: 1, texts: preview.texts.slice(0, 1) }),
    '1 mention in 1 text is rewritten.',
  )
  assert.equal(mentionSentence({ mention_count: 0, texts: [] }), 'No mentions to rewrite.')
})

test('names each text by its Task’s number, not its id', () => {
  assert.deepEqual(
    textLines(preview.texts).map((l) => l.line),
    ['T-1040, text: T-1041 → T-2', 'T-1041, Handoff note: T-1040 → T-1, T-1090 → T-3'],
  )
})

test('says what was done', () => {
  assert.equal(doneSentence(preview), 'Renumbered: the 3 Tasks are now T-1 to T-3.')
  assert.equal(doneSentence({ task_count: 1, new_first: 1, new_last: 1 }), 'Renumbered: the Task is now T-1.')
})
