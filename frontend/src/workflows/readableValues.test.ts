import assert from 'node:assert/strict'
import { readFileSync } from 'node:fs'
import { test } from 'node:test'
import { readableValues } from './readableValues.ts'

const triage = readFileSync(
  new URL('./fixtures/pipeline.yaml', import.meta.url),
  'utf8',
)

const READY = ['steps', 1, 'cases', 'ready_for_agent']
const GO = [...READY, 1, 'cases', 'go']

/** Each value as `step.field`, with its choices where a Condition may read it. */
const named = (text: string, path: (string | number | boolean)[]) =>
  readableValues(text, path).map(({ step, field, choices }) =>
    choices ? `${step}.${field}: ${choices.join(' ')}` : `${step}.${field}`,
  )

const TRIAGE = [
  'triage.outcome: ready_for_agent needs_info ready_for_human wontfix blocked',
  'triage.category: bug enhancement',
  'triage.comment',
]

test('a Step reads nothing of itself, or of what is yet to run', () => {
  assert.deepEqual(named(triage, ['steps', 0]), [])
  assert.deepEqual(named(triage, ['steps', 1]), TRIAGE)
})

test('in a branch, the Steps before it and before the Conditions around it are read', () => {
  assert.deepEqual(named(triage, [...READY, 1]), [
    ...TRIAGE,
    'approve.answer: go no',
    'approve.note',
  ])
  // `report`, after `implement`, in a branch of a branch.
  assert.deepEqual(named(triage, [...GO, 3]), [
    ...TRIAGE,
    'approve.answer: go no',
    'approve.note',
    'implement.outcome: done needs_info blocked',
    'implement.summary',
  ])
  // Another case of the same Condition has run none of these.
  assert.deepEqual(named(triage, ['steps', 1, 'otherwise', 0]), TRIAGE)
})

test('what is made inside a branch is not read after its Condition', () => {
  const after = `${triage}  - id: last\n    type: notify\n    message: x\n`
  assert.deepEqual(named(after, ['steps', 2]), TRIAGE)
})

test('only a required choice may be read by a Condition', () => {
  const text = `steps:
  - id: a
    type: agent
    output:
      type: object
      required: [yes_no, count]
      properties:
        yes_no: { type: boolean, enum: [true, false] }
        count: { enum: [1, 2] }
        maybe: { enum: [x] }
        free:
  - id: b
    type: condition
    cases: { true: [{ id: c, type: notify }] }
`
  const values = ['a.yes_no: true false', 'a.count: 1 2', 'a.maybe', 'a.free']
  assert.deepEqual(named(text, ['steps', 1]), values)
  assert.deepEqual(named(text, ['steps', 1, 'cases', true, 0]), values)
})

test('a Step that is not filled in, or text that is not a Workflow, gives nothing', () => {
  const text = 'steps:\n- { id: a, type: agent, output: 3 }\n- { id: g, type: gate }\n- { id: b }\n'
  assert.deepEqual(named(text, ['steps', 2]), ['g.answer', 'g.note'])
  assert.deepEqual(named('a: [\n', ['steps', 0]), [])
  assert.deepEqual(named('steps: 3\n', ['steps', 0]), [])
})

test('a Gate reads as its answer names, whether the file writes names or objects', () => {
  const text = `steps:
  - id: ask
    type: gate
    message: Go?
    answers:
      - go
      - { answer: no, does: Nothing is written }
  - id: after
    type: notify
    message: x
`
  assert.deepEqual(named(text, ['steps', 1]), ['ask.answer: go no', 'ask.note'])
})

test('a description step makes no values for the Steps after it, in a body or out of it', () => {
  const step = (id: string, extra = '') =>
    `{ id: ${id}, type: agent, output: { type: object, properties: { text: { type: string } } }${extra} }`
  const marked = ', pull_request: { body: text }'
  const text =
    `steps:\n  - ${step('a')}\n  - ${step('b', marked)}\n` +
    `  - { id: r, type: repeat, steps: [${step('c', marked)}] }\n  - { id: end, type: notify }\n`
  assert.deepEqual(named(text, ['steps', 3]), ['a.text'])
})
