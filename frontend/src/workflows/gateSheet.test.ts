import assert from 'node:assert/strict'
import { test } from 'node:test'
import { gateDock } from './runView.ts'
import { gateSheet } from './gateSheet.ts'

const gate = (extra: object = {}) => ({
  state: 'at_gate',
  gate: {
    step_key: 'ask',
    message: 'Post it?',
    answers: ['go', 'no'],
    effects: [
      { answer: 'go', effect: 'Posts the brief.' },
      { answer: 'no', effect: null },
    ],
    track: 'small',
    workflow_name: 'Implement',
    workflow_gate_count: 2,
    ...extra,
  },
})

const sheetOf = (extra: object = {}) => gateSheet(gateDock(gate(extra))!)

test('the sheet orders what the Run wants, what each Answer will do, the evidence, then the Answers', () => {
  const sheet = sheetOf()
  assert.deepEqual(Object.keys(sheet), ['wants', 'effects', 'evidence', 'answers'])
  assert.equal(sheet.wants, 'Post it?')
  assert.deepEqual(sheet.answers, ['go', 'no'])
})

test('an Answer with nothing said of what it does is left out of what the Answers will do', () => {
  assert.deepEqual(sheetOf().effects, [{ answer: 'go', effect: 'Posts the brief.' }])
  assert.deepEqual(sheetOf({ effects: [] }).effects, [])
})

test('the evidence names the Track, the Workflow and its Gates, and is folded by default', () => {
  const [about] = sheetOf().evidence
  assert.equal(about.title, 'The Run')
  assert.deepEqual(about.lines, ['Track: small', 'Workflow: Implement, 2 Gates'])
  assert.equal(about.open, false)
})

test('only the fold about the Run links to the Track picks', () => {
  const sheet = sheetOf({ track_change: { from_track: 'trivial', to_track: 'large', reason: 'Big.', workflow_name: 'large' } })
  assert.deepEqual(
    sheet.evidence.map((fold) => [fold.title, fold.trackPicks === true]),
    [['The Run', true], ['Reason, from the Agent', false], ['Workflow that would run', false]],
  )
})

test('a Workflow with one Gate and a Task with no Track say so', () => {
  const [about] = sheetOf({ track: null, workflow_gate_count: 1 }).evidence
  assert.deepEqual(about.lines, ['Track: untriaged', 'Workflow: Implement, 1 Gate'])
})

test('the evidence holds the list a Delegate step will write, with its Workflow', () => {
  const sheet = sheetOf({
    delegations: [
      {
        workflow_name: 'Implement',
        items: [{ title: 'One', body: 'First.' }],
        problem: null,
      },
    ],
  })
  const list = sheet.evidence.find((section) => section.title === 'Child Tasks to create')
  assert.deepEqual(list?.lines, ['One'])
  assert.deepEqual(list?.items, [{ title: 'One', body: 'First.' }])
  assert.equal(list?.open, false)
})

test('at the Track change Gate what the Run wants is the change, and the reason is evidence', () => {
  const sheet = sheetOf({
    step_key: 'cdeck:track',
    message: 'Move the Task? Reason given: Big.',
    track_change: {
      from_track: 'trivial',
      to_track: 'large',
      reason: 'Big.',
      workflow_name: 'Breakdown',
    },
  })
  assert.equal(sheet.wants, 'Change the Track: trivial → large?')
  const reason = sheet.evidence.find((section) => section.title === 'Reason, from the Agent')
  assert.deepEqual(reason?.lines, ['Big.'])
  const next = sheet.evidence.find((section) => section.title === 'Workflow that would run')
  assert.deepEqual(next?.lines, ['Breakdown'])
})

test('a Gate from an older server, with no effects or facts, still has a sheet', () => {
  const sheet = gateSheet(
    gateDock({ state: 'at_gate', gate: { step_key: 'a', message: 'M', answers: ['go'] } })!,
  )
  assert.deepEqual(sheet.effects, [])
  assert.deepEqual(sheet.evidence, [])
})
