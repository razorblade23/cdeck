import assert from 'node:assert/strict'
import { test } from 'node:test'
import { answerToSend, gateDock } from './gateDock.ts'
import { gateFindingsView, marksToSend, pressed, type GateFindings } from './gateFindings.ts'

const found: GateFindings = {
  listed: [
    {
      step_key: 'review',
      number: 1,
      title: 'Total is wrong',
      where: 'lib/total.kt:7',
      problem: 'It adds twice.',
      trigger: 'A refund',
      path: '',
      outcome: 'Twice the sum',
    },
  ],
  answers: [
    { answer: 'wrong', state: 'rejected' },
    { answer: 'defer', state: 'deferred' },
    { answer: 'stop', state: null },
  ],
}

test('a Gate lists the findings and says what each Answer does to those you leave', () => {
  const view = gateFindingsView(found, {})

  assert.deepEqual(view.items, [
    {
      key: 'review#1',
      number: 1,
      title: 'Total is wrong',
      facts: 'review · lib/total.kt:7',
      problem: 'It adds twice.',
      wrong: ['Trigger: A refund', 'Outcome: Twice the sum'],
      mark: null,
    },
  ])
  assert.equal(
    view.hint,
    'Your Answer counts for each finding you don’t mark: wrong rejects it and defer defers it. ' +
      'With stop, marks don’t count and the findings stay open.',
  )
  assert.equal(gateFindingsView({ ...found, listed: [] }, {}).hint, null)
})

test('a mark is taken off by pressing it again, and only marked findings are sent', () => {
  const marked = pressed({}, 'review#1', 'rejected')
  assert.equal(gateFindingsView(found, marked).items[0].mark, 'rejected')
  assert.equal(pressed(marked, 'review#1', 'deferred')['review#1'], 'deferred')
  assert.deepEqual(marksToSend(found, pressed(marked, 'review#1', 'rejected')), [])
  assert.deepEqual(marksToSend(found, { ...marked, 'gone#2': 'deferred' }), [
    { step_key: 'review', number: 1, state: 'rejected' },
  ])
  assert.deepEqual(marksToSend(null, marked), [])
})

test('the dock holds the findings of the Gate, and an Answer sends the marks', () => {
  const dock = gateDock({
    state: 'at_gate',
    gate: { step_key: 'o', message: 'Still blocked.', answers: ['wrong'], findings: found },
  })
  assert.equal(dock?.findings, found)
  const marks = marksToSend(found, { 'review#1': 'deferred' })
  assert.deepEqual(answerToSend('wrong', '', ['wrong'], marks), {
    answer: 'wrong',
    note: null,
    findings: marks,
  })
})
