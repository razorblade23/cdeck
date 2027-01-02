import assert from 'node:assert/strict'
import { readFileSync } from 'node:fs'
import { test } from 'node:test'
import {
  caretAfterSelecting,
  caretAfterTyping,
  closesOffers,
  holdsReferences,
  insertReference,
  offeredReferences,
  offersAt,
  referenceAt,
} from './references.ts'
import type { Path } from './stepTree'

const triage = readFileSync(
  new URL('./fixtures/pipeline.yaml', import.meta.url),
  'utf8',
)

const READY = ['steps', 1, 'cases', 'ready_for_agent']
const ALWAYS = ['task', 'issue', 'task.title', 'open_issues', 'files', 'commits', 'glossary', 'kinds', 'areas', 'history', 'parallel_work', 'open_tasks', 'your_words', 'tasks_folder', 'blocked_by']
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

const PROMPT: Path = ['steps', 0, 'prompt']
const ONE = 'steps:\n  - id: a\n    type: agent\n    prompt: x\n'

test('the list is open only where a reference is being typed in a text that may hold one', () => {
  assert.deepEqual(offersAt(ONE, PROMPT, 'See {{ ', 7), ALWAYS)
  assert.deepEqual(offersAt(ONE, PROMPT, 'See {{ ti', 9), ['task.title'])
  // Closed: no `{{`, nothing that matches, a field with no references, or no caret held.
  assert.deepEqual(offersAt(ONE, PROMPT, 'See ', 4), [])
  assert.deepEqual(offersAt(ONE, PROMPT, 'See {{ zz', 9), [])
  assert.deepEqual(offersAt(ONE, ['description'], 'See {{ ', 7), [])
  assert.deepEqual(offersAt(ONE, PROMPT, 'See {{ ', null), [])
})

test('your words are offered in a prompt only', () => {
  assert.deepEqual(offersAt(ONE, PROMPT, '{{ your', 7), ['your_words'])
  assert.deepEqual(offersAt(ONE, ['steps', 0, 'message'], '{{ your', 7), [])
})

test("the other Tasks are offered in an Agent step's prompt only", () => {
  assert.deepEqual(offersAt(ONE, PROMPT, '{{ tasks', 8), ['open_tasks', 'tasks_folder'])
  assert.deepEqual(offersAt(ONE, PROMPT, '{{ blocked', 10), ['blocked_by'])
  assert.deepEqual(offersAt(ONE, ['steps', 0, 'message'], '{{ blocked', 10), [])
  const model = 'steps:\n  - id: a\n    type: model\n    prompt: x\n'
  assert.deepEqual(offersAt(model, PROMPT, '{{ blocked', 10), [])
  assert.deepEqual(offersAt(model, PROMPT, '{{ tasks_', 9), [])
})

test('typing opens the list, moving the caret never does, and a selection closes it', () => {
  assert.equal(caretAfterTyping(false, 7), 7)
  assert.equal(caretAfterTyping(true, 7), null)
  assert.equal(caretAfterSelecting(null, 7, 7), null)
  assert.equal(caretAfterSelecting(7, 4, 4), 4)
  assert.equal(caretAfterSelecting(7, 4, 7), null)
})

test('Escape closes an open list, and is left to the panel otherwise', () => {
  assert.equal(closesOffers('Escape', true), true)
  assert.equal(closesOffers('Escape', false), false)
  assert.equal(closesOffers('Enter', true), false)
})

test("a Model step's output is offered to the Steps after it, and its prompt takes references", () => {
  const text = `steps:
  - id: size
    type: model
    output:
      type: object
      required: [size]
      properties: { size: { type: string, enum: [small, large] } }
  - { id: after, type: notify }
`
  assert.ok(offeredReferences(text, ['steps', 1]).includes('size.size'))
  assert.deepEqual(offersAt(text, ['steps', 1, 'prompt'], 'Is {{ si', 8), ['size.size'])
})
