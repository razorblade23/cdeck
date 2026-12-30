import assert from 'node:assert/strict'
import { test } from 'node:test'
import { lastAnswer, stepCard } from './stepCard.ts'
import { readStepTree, stepById } from './stepTree.ts'

type Checked = {
  error: string | null
  sentences: Record<string, string>
  reads?: Record<string, string[]>
  used_by?: Record<string, string[]>
}
const lastSentences = (previous: Record<string, string>, answer: Checked | undefined) =>
  lastAnswer(previous, answer, (a) => a.sentences)
const lastReads = (previous: Record<string, string[]>, answer: Checked | undefined) =>
  lastAnswer(previous, answer, (a) => a.reads ?? {})
const lastUsedBy = (previous: Record<string, string[]>, answer: Checked | undefined) =>
  lastAnswer(previous, answer, (a) => a.used_by ?? {})

const cards = (steps: string) =>
  readStepTree(`steps:\n${steps}`).tree!.steps.map((step) => stepCard(step))

const facts = (steps: string) =>
  cards(steps).map((card) => [
    card.kind,
    ...card.facts.map((fact) => `${fact.label}: ${fact.value}`),
  ])

test('a card says its kind and the essentials of it', () => {
  assert.deepEqual(
    facts(`
  - { id: a, type: agent, skill: implement, grants: [node, tests] }
  - { id: c, type: condition, value: a.outcome }
  - { id: i, type: issue, comment: Done }
  - { id: n, type: notify, message: Look }
  - { id: g, type: gate, message: Go?, answers: [go, no] }
`),
    [
      ['Agent step', 'Skill: implement', 'Changes files: Yes'],
      ['Condition step', 'Value: a.outcome'],
      ['Issue step', 'Comments: Done'],
      ['Notify step', 'Message: Look'],
      ['Gate', 'Message: Go?', 'Answers: go, no'],
    ],
  )
})

test('a card says what is not set yet, and leaves out what an Issue step does not do', () => {
  assert.deepEqual(
    facts(`
  - { id: a, type: agent, changes_files: false }
  - { id: c, type: condition }
  - { id: i, type: issue }
  - { id: g, type: gate }
`),
    [
      ['Agent step', 'Skill: None', 'Changes files: No'],
      ['Condition step', 'Value: Not set'],
      ['Issue step'],
      ['Gate', 'Message: Not set', 'Answers: Not set'],
    ],
  )
})

test('a Model step card says where it runs', () => {
  assert.deepEqual(
    facts(`
  - { id: a, type: model, backend: laptop, model: qwen3 }
  - { id: b, type: model }
`),
    [
      ['Model step', 'Backend: laptop'],
      ['Model step', 'Backend: Claude'],
    ],
  )
})

test('Delegate, Join and Combine cards say what they name', () => {
  assert.deepEqual(
    facts(`
  - { id: d, type: delegate, tasks: make, workflow: implement, approved_by: ok }
  - { id: j, type: join, delegate: d }
  - { id: c, type: combine, join: j }
  - { id: e, type: combine }
`),
    [
      ['Delegate step', 'Child Tasks from: make', 'Workflow: implement', 'Approved by: ok'],
      ['Join step', 'Waits for: d'],
      ['Combine step', 'Joins: j'],
      ['Combine step', 'Joins: Not set'],
    ],
  )
})

test('a Gate card lists the names of answers written as names or as {answer, does}', () => {
  assert.deepEqual(
    facts(`
  - id: g
    type: gate
    message: Go?
    answers:
      - go
      - { answer: no, does: Nothing is written }
`),
    [['Gate', 'Message: Go?', 'Answers: go, no']],
  )
})

test('a Gate card says what an answer does to findings', () => {
  assert.deepEqual(
    facts(`
  - id: g
    type: gate
    message: Go?
    answers:
      - { answer: wrong, findings: rejected, does: Carry on }
      - stop
`),
    [['Gate', 'Message: Go?', 'Answers: wrong (findings: rejected), stop']],
  )
})

test('a Task step says its Labels and its Note', () => {
  assert.deepEqual(
    facts(`
  - { id: t, type: task, add: [triaged], remove: [needs-triage], note: Looked }
  - { id: u, type: task, note: Only }
`),
    [
      ['Task step', 'Adds Labels: triaged', 'Removes Labels: needs-triage', 'Note: Looked'],
      ['Task step', 'Note: Only'],
    ],
  )
})

test('a Merge step card has a kind and no facts', () => {
  assert.deepEqual(facts(`\n  - { id: m, type: merge }\n`), [['Merge step']])
})

test('a Combine card says that an Agent may resolve Conflicts and that a Gate then follows', () => {
  const conflicts = 'Conflicts: An Agent may resolve them, and a Gate then follows'
  assert.deepEqual(
    facts(`
  - { id: a, type: combine, join: j, resolve: {} }
  - { id: b, type: combine, join: j, resolve: { agent: codex } }
  - { id: c, type: combine, join: j, resolve: }
`),
    [
      ['Combine step', 'Joins: j', conflicts],
      ['Combine step', 'Joins: j', conflicts],
      // An empty one says neither yes nor no, so the file is invalid and the card promises nothing.
      ['Combine step', 'Joins: j'],
    ],
  )
})

test('a Delegate card says that an Agent may resolve Conflicts and that no Gate follows', () => {
  assert.deepEqual(
    facts(`
  - { id: a, type: delegate, tasks: t, workflow: w, approved_by: g, resolve: {} }
`),
    [
      [
        'Delegate step',
        'Child Tasks from: t',
        'Workflow: w',
        'Approved by: g',
        'Conflicts: An Agent may resolve them, and no Gate follows',
      ],
    ],
  )
})

test('a card of an Agent step lists its Verify commands', () => {
  assert.deepEqual(
    facts(`
  - { id: a, type: agent, verify: { commands: [{ run: make lint }, { run: make test, dir: x }] } }
  - { id: b, type: agent, verify: }
`),
    [
      [
        'Agent step',
        'Skill: None',
        'Changes files: Yes',
        'Verify commands: make lint; make test',
      ],
      ['Agent step', 'Skill: None', 'Changes files: Yes'],
    ],
  )
})

const first = (steps: string, sentences: Record<string, string> = {}) =>
  stepCard(readStepTree(`steps:\n${steps}`).tree!.steps[0], sentences)

test('a card leads with the sentence of the latest check, and with the kind before one', () => {
  const step = '  - { id: a, type: agent, skill: implement }\n'
  assert.equal(first(step, { a: 'Runs the implement skill.' }).sentence, 'Runs the implement skill.')
  assert.equal(first(step).sentence, 'Agent step')
  assert.equal(first(step, { other: 'Not this one.' }).sentence, 'Agent step')
})

test('an answer replaces the sentences, a problem with it included; none or an unparsed text keeps the last', () => {
  const last = { a: 'Old.' }
  assert.deepEqual(lastSentences(last, { error: null, sentences: { a: 'New.' } }), { a: 'New.' })
  assert.deepEqual(lastSentences(last, { error: 'bad', sentences: { a: 'Half.' } }), { a: 'Half.' })
  assert.deepEqual(lastSentences(last, { error: 'bad', sentences: {} }), last)
  assert.deepEqual(lastSentences(last, undefined), last)
})

test('a card lists the Steps it reads from the latest check, and none when it reads nothing', () => {
  const step = '  - { id: a, type: agent, skill: implement }\n'
  const card = (reads: Record<string, string[]>) =>
    stepCard(readStepTree(`steps:\n${step}`).tree!.steps[0], {}, reads)
  assert.deepEqual(card({ a: ['x', 'y'] }).reads, ['x', 'y'])
  assert.deepEqual(card({ a: [] }).reads, [])
  assert.deepEqual(card({ other: ['x'] }).reads, [])
  assert.deepEqual(stepCard(readStepTree(`steps:\n${step}`).tree!.steps[0]).reads, [])
})

test('reads follow the same answers as the sentences', () => {
  const last = { a: ['x'] }
  assert.deepEqual(lastReads(last, { error: null, sentences: { a: 'S' }, reads: { a: ['y'] } }), { a: ['y'] })
  assert.deepEqual(lastReads(last, { error: 'bad', sentences: { a: 'S' }, reads: { a: [] } }), { a: [] })
  assert.deepEqual(lastReads(last, { error: 'bad', sentences: {}, reads: {} }), last)
  assert.deepEqual(lastReads(last, undefined), last)
})

test('a Step is found by its id, in a branch too', () => {
  const tree = readStepTree(`steps:
  - { id: c, type: condition, value: a.outcome, cases: { 'true': [{ id: b, type: notify, message: Hi }] } }
`).tree!
  assert.equal(stepById(tree, 'b')?.id, 'b')
  assert.equal(stepById(tree, 'c')?.id, 'c')
  assert.equal(stepById(tree, 'zz'), null)
})

test('who reads a Step follows the same answers as the sentences', () => {
  const before = { plan: ['tell'] }
  const answer = (error: string | null, sentences: Record<string, string>, used_by: Record<string, string[]>) => ({
    error,
    sentences,
    used_by,
  })
  assert.deepEqual(lastUsedBy(before, undefined), before)
  assert.deepEqual(lastUsedBy(before, answer('bad', {}, {})), before)
  assert.deepEqual(lastUsedBy(before, answer(null, { a: 'S' }, { plan: [] })), { plan: [] })
  assert.deepEqual(lastUsedBy(before, answer('bad', { a: 'S' }, { plan: ['pick'] })), { plan: ['pick'] })
})
