import assert from 'node:assert/strict'
import { test } from 'node:test'
import { answerToSend, gateDock } from './gateDock.ts'

const gated = {
  state: 'at_gate',
  gate: { step_key: 'ask', message: 'Post it?', answers: ['go', 'no'] },
}

test('a Run At a Gate pins its message and answers, and no other Run pins a Gate', () => {
  assert.deepEqual(gateDock(gated), {
    stepKey: 'ask',
    message: 'Post it?',
    answers: ['go', 'no'],
    effects: [],
    about: null,
    delegations: [],
    trackChange: null,
    resolutions: null,
    findings: null,
    suggestion: null,
  })
  assert.equal(gateDock({ state: 'running', gate: null }), null)
  assert.equal(gateDock({ state: 'at_gate', gate: null }), null)
  assert.equal(gateDock({ state: 'completed', gate: gated.gate }), null)
})

test('the Gate for a Track change shows the Assessment before and after, the Tracks, the rule, the reason and the Workflow', () => {
  const dock = gateDock({
    state: 'at_gate',
    gate: {
      step_key: 'cdeck:track',
      message: 'Move the Task?',
      answers: ['go', 'no'],
      track_change: {
        from_track: 'trivial',
        to_track: 'large',
        reason: '{{ issue }} <b>big</b>',
        workflow_name: 'Breakdown',
        assessment_before: { kind: 'technical', effort: 'trivial', areas: [] },
        assessment_after: { kind: 'technical', effort: 'large', areas: ['auth'] },
        to_place: 3,
      },
    },
  })

  assert.deepEqual(dock?.trackChange, {
    change: 'trivial → large',
    before: 'technical · trivial',
    after: 'technical · large · auth',
    rule: 'rule 4, large',
    reason: '{{ issue }} <b>big</b>',
    workflow: 'Breakdown',
  })
  assert.deepEqual(dock?.answers, ['go', 'no'])
})

test('a Track change from untriaged with no usable Workflow says so', () => {
  const view = gateDock({
    state: 'at_gate',
    gate: {
      step_key: 'cdeck:track',
      message: 'Move the Task?',
      answers: ['go', 'no'],
      track_change: { from_track: null, to_track: 'small', reason: 'x', workflow_name: null },
    },
  })?.trackChange

  assert.equal(view?.change, 'untriaged → small')
  assert.equal(view?.workflow, 'none: no Workflow can run for it')
})

test('an Answer is one of the Gate answers, and its note is optional and trimmed', () => {
  const answers = ['go', 'no']
  assert.deepEqual(answerToSend('go', '  with care ', answers), { answer: 'go', note: 'with care' })
  assert.deepEqual(answerToSend('no', '   ', answers), { answer: 'no', note: null })
  assert.deepEqual(answerToSend('maybe', '', answers), { error: 'Pick one of the answers.' })
  assert.deepEqual(answerToSend(null, '', answers), { error: 'Pick one of the answers.' })
})

test('a Gate that a Delegate step names shows the child Workflow and the list it begins on', () => {
  const dock = gateDock({
    state: 'at_gate',
    gate: {
      step_key: 'ok',
      message: 'Go?',
      answers: ['go'],
      delegations: [
        {
          workflow_name: 'Implement',
          items: [
            { title: 'One', body: 'First.' },
            { title: 'Two', body: '' },
          ],
          problem: null,
        },
      ],
    },
  })

  assert.equal(dock?.delegations.length, 1)
  assert.match(
    dock?.delegations[0].heading ?? '',
    /Child Run of Implement on each of the 2 Child Tasks/,
  )
  assert.deepEqual(dock?.delegations[0].items[0], {
    title: 'One',
    body: 'First.',
  })
})
