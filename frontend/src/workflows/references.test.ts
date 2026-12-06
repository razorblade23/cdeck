import assert from 'node:assert/strict'
import { readFileSync } from 'node:fs'
import { test } from 'node:test'
import { holdsReferences, insertReference, offeredReferences, referenceAt } from './references.ts'

const triage = readFileSync(
  new URL('../../../docs/workflows/triage.yaml', import.meta.url),
  'utf8',
)

const READY = ['steps', 1, 'cases', 'ready_for_agent']
const ALWAYS = ['issue', 'task.title']
const TRIAGE = ['triage.outcome', 'triage.category', 'triage.comment']
const APPROVE = ['approve.answer', 'approve.note']

test("only a Step's prompt, message and comment may hold references", () => {
  for (const field of ['prompt', 'message', 'comment']) {
    assert.ok(holdsReferences([...READY, 1, field]), field)
  }
  assert.ok(!holdsReferences(['steps', 0, 'skill']))
  assert.ok(!holdsReferences(['description']))
})

test('the first Step is offered the Issue and the Task, which every Step has', () => {
  assert.deepEqual(offeredReferences(triage, ['steps', 0]), ALWAYS)
})

test("in a branch, a Gate's answer and note and an Agent step's output are offered", () => {
  assert.deepEqual(offeredReferences(triage, [...READY, 1]), [...ALWAYS, ...TRIAGE, ...APPROVE])
  assert.deepEqual(offeredReferences(triage, [...READY, 1, 'cases', 'go', 3]), [
    ...ALWAYS,
    ...TRIAGE,
    ...APPROVE,
    'implement.outcome',
    'implement.summary',
  ])
  assert.deepEqual(offeredReferences(triage, ['steps', 1, 'otherwise', 0]), [...ALWAYS, ...TRIAGE])
})

test('after a Condition, nothing made inside its branches is offered', () => {
  const after = `${triage}  - id: last\n    type: notify\n    message: x\n`
  assert.deepEqual(offeredReferences(after, ['steps', 2]), [...ALWAYS, ...TRIAGE])
})

test('a field whose name `{{ }}` cannot hold is not offered', () => {
  const text = `steps:
  - id: a
    type: agent
    output: { type: object, properties: { pull-request: {}, 'two words': {}, a.b: {}, _ok2: {} } }
  - { id: b, type: notify }
`
  assert.deepEqual(offeredReferences(text, ['steps', 1]), [...ALWAYS, 'a._ok2'])
})

test('of two Steps with one id the later is read, even where it makes nothing', () => {
  const text = `steps:
  - { id: a, type: gate }
  - { id: a, type: agent }
  - { id: b, type: notify }
`
  assert.deepEqual(offeredReferences(text, ['steps', 2]), ALWAYS)
})

/** The text and the caret, written as `|`. */
const at = (marked: string) => ({ value: marked.replace('|', ''), caret: marked.indexOf('|') })

const query = (marked: string) => {
  const { value, caret } = at(marked)
  return referenceAt(value, caret)?.query ?? null
}

test('a reference is being typed from `{{` until it is closed or left', () => {
  assert.equal(query('Take {{|'), '')
  assert.equal(query('Take {{ tri|'), 'tri')
  assert.equal(query('{{ a.b }} and {{task.|'), 'task.')
  assert.equal(query('{{{|'), '')
  for (const none of ['{|', 'x|', '{{ issue }}|', '{{ issue }|', '{{ two words|', '{{\n|', '|{{']) {
    assert.equal(query(none), null, none)
  }
})

const choose = (marked: string, reference: string) => {
  const { value, caret } = at(marked)
  const made = insertReference(value, caret, reference)
  return `${made.value.slice(0, made.caret)}|${made.value.slice(made.caret)}`
}

test('choosing a reference writes it whole, and puts the caret after it', () => {
  assert.equal(choose('Take {{|', 'issue'), 'Take {{ issue }}|')
  assert.equal(choose('Take {{ tri| now', 'triage.comment'), 'Take {{ triage.comment }}| now')
  // Text after the caret that is no part of a reference is kept.
  assert.equal(choose('{{|hello }', 'issue'), '{{ issue }}|hello }')
})

test('choosing inside a reference that is closed replaces it', () => {
  assert.equal(choose('{{ | }}.', 'issue'), '{{ issue }}|.')
  assert.equal(choose('{{ tri|age.comment }}', 'task.title'), '{{ task.title }}|')
  assert.equal(choose('{{|}}', 'issue'), '{{ issue }}|')
})

test('without a `{{` at the caret nothing is inserted', () => {
  assert.equal(choose('plain|', 'issue'), 'plain|')
})
