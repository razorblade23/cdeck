import assert from 'node:assert/strict'
import { test } from 'node:test'
import { closedBy, suggestionView, withAnswer, type Suggestion } from './suggestion.ts'
import { gateDock } from './gateDock.ts'
import { gateSheet } from './gateSheet.ts'
import { cardRunLine } from './runSummary.ts'

const related = (number: number, more: object = {}) => ({
  task_id: number + 100,
  number,
  title: `Task ${number}`,
  column: 'later' as const,
  parent_id: null,
  ...more,
})

const suggestion = (more: Partial<Suggestion> = {}): Suggestion => ({
  run_id: 7,
  value: 'duplicate',
  question: 'Duplicate of T-12?',
  reason: 'The same words.',
  related: [related(12)],
  assessment: { kind: 'technical', effort: 'small', areas: ['ui', 'auth'] },
  track: 'small',
  answer: null,
  ...more,
})

const run = (of: Suggestion | null, step_key = 'cdeck:suggestion') => ({
  state: 'at_gate',
  suggestion: of,
  gate: {
    step_key,
    message: 'Long text.',
    answers: ['accept', 'refuse'],
    effects: [{ answer: 'accept', effect: 'Ends the Run.' }],
  },
})

test('the Gate shows the reason, each related Task with its Column, the Assessment and the Track', () => {
  const view = suggestionView(
    suggestion({
      related: [
        related(12),
        related(13, { column: 'done' }),
        // A Child Task in Later is Open.
        related(14, { parent_id: 1 }),
      ],
    }),
  )
  assert.equal(view.reason, 'The same words.')
  assert.deepEqual(view.related, [
    { taskId: 112, name: 'T-12', title: 'Task 12', column: 'Later' },
    { taskId: 113, name: 'T-13', title: 'Task 13', column: 'Done' },
    { taskId: 114, name: 'T-14', title: 'Task 14', column: 'Open' },
  ])
  assert.equal(view.assessment, 'technical · small · ui, auth')
  assert.equal(view.track, 'small')
})

test('a Close suggestion and a blocker have buttons of their own', () => {
  for (const value of ['duplicate', 'already_done', 'not_worth_doing']) {
    assert.deepEqual(suggestionView(suggestion({ value })).labels, {
      accept: 'Close as wontfix',
      refuse: 'Keep it',
    })
  }
  assert.deepEqual(suggestionView(suggestion({ value: 'blocked' })).labels, {
    accept: 'Add blocker',
    refuse: 'Go on without it',
  })
})

test('the sheet of a suggestion asks its question, and words the Answers as its buttons do', () => {
  const sheet = gateSheet(gateDock(run(suggestion()))!)
  assert.equal(sheet.wants, 'Duplicate of T-12?')
  assert.equal(sheet.wantsIsMessage, false)
  assert.equal(sheet.suggestion?.reason, 'The same words.')
  assert.deepEqual(sheet.effects, [{ answer: 'Close as wontfix', effect: 'Ends the Run.' }])
  // What is sent stays the Gate's own answers.
  assert.deepEqual(sheet.answers, ['accept', 'refuse'])
})

test('any other Gate shows no suggestion, even on a Run that had one', () => {
  const sheet = gateSheet(gateDock(run(suggestion({ answer: 'refuse' }), 'ask'))!)
  assert.equal(sheet.suggestion, null)
  assert.equal(sheet.wants, 'Long text.')
})

type Summary = NonNullable<Parameters<typeof cardRunLine>[0]>
const summary = (state: Summary['state'], run_id = 7) =>
  ({ run_id, state, step_key: 'cdeck:suggestion' }) as Summary

test('the Card asks the question where the line of a Gate is', () => {
  const line = cardRunLine(summary('at_gate'), suggestion())
  assert.equal(line?.state, 'Duplicate of T-12?')
  assert.equal(line?.tone, 'gate')
  assert.equal(line?.detail, null)
})

test('the Card of a Done Task says why it was closed, and of another Run says what it did', () => {
  const accepted = suggestion({ answer: 'accept' })
  const line = cardRunLine(summary('completed'), accepted)
  assert.equal(line?.state, 'Closed as a duplicate of T-12')
  assert.equal(line?.tone, 'quiet')
  // A suggestion of an earlier Run says nothing of this one.
  assert.equal(cardRunLine(summary('at_gate', 8), suggestion())?.state, 'At a Gate')
  assert.equal(cardRunLine(summary('completed', 8), accepted)?.state, 'Last Run: Completed')
})

test('a Task closed by a suggestion says why, with the first related Task to link', () => {
  const closed = (more: Partial<Suggestion>) => closedBy(suggestion({ answer: 'accept', ...more }))
  assert.deepEqual(closed({ related: [related(12), related(13)] }), {
    text: 'Closed as a duplicate of T-12 and 1 more',
    before: 'Closed as a duplicate of ',
    task: { taskId: 112, name: 'T-12' },
    after: ' and 1 more',
  })
  assert.equal(closed({ related: [] })?.text, 'Closed as a duplicate')
  assert.equal(closed({ value: 'already_done' })?.text, 'Closed as already done')
  assert.equal(closed({ value: 'already_done' })?.task, null)
  assert.equal(closed({ value: 'not_worth_doing' })?.text, 'Closed as not worth doing')
  assert.equal(closed({ value: 'blocked' }), null)
  assert.equal(closedBy(suggestion()), null)
  assert.equal(closedBy(null), null)
})

test('an Answer is sent again with each answer to the questions of a finish', () => {
  const sent = { answer: 'accept', note: 'Yes.' }
  const first = withAnswer(sent, { finish_children: 'wontfix' })
  assert.deepEqual(first, { ...sent, children: 'wontfix' })
  assert.deepEqual(withAnswer(first, { runs_answered: [3] }), {
    ...sent,
    children: 'wontfix',
    runs_answered: [3],
  })
})
