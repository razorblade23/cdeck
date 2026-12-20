import assert from 'node:assert/strict'
import { readFileSync } from 'node:fs'
import { test } from 'node:test'
import { parseDocument } from 'yaml'
import { readStepTree, type StepList, type TreeStep } from './stepTree.ts'

const triage = readFileSync(
  new URL('./fixtures/pipeline.yaml', import.meta.url),
  'utf8',
)

const read = (text: string): StepList => {
  const reading = readStepTree(text)
  assert.equal(reading.reason, null)
  return reading.tree!
}

/** Every Step, a Condition's cases in file order and then its `otherwise`. */
const all = (list: StepList): TreeStep[] =>
  list.steps.flatMap((step) =>
    step.kind === 'condition' ? [step, ...step.branches.flatMap(all)] : [step],
  )

const named = (list: StepList, id: string) => all(list).find((step) => step.id === id)!

/** What was read of a Step, without where it stands. */
const essentials = (step: TreeStep) => {
  const { path: _path, range: _range, fields: _fields, ...rest } = step
  // Where a Gate's answer names are written is tested of its own.
  if ('answerPaths' in rest) delete (rest as { answerPaths?: unknown }).answerPaths
  return rest
}

test('the reference triage Workflow is read as its tree of Steps', () => {
  const tree = read(triage)
  assert.deepEqual(
    tree.steps.map((step) => [step.id, step.kind]),
    [
      ['triage', 'agent'],
      ['route', 'condition'],
    ],
  )
  const route = named(tree, 'route')
  assert.equal(route.kind, 'condition')
  assert.deepEqual(
    route.kind === 'condition' && route.branches.map((b) => [b.name, b.otherwise, b.steps.length]),
    [
      ['needs_info', false, 3],
      ['ready_for_agent', false, 2],
      ['ready_for_human', false, 1],
      ['wontfix', false, 1],
      ['blocked', false, 1],
      ['otherwise', true, 1],
    ],
  )
  assert.equal(all(tree).length, 19)
})

test('each Step of the reference Workflow has the essentials of its kind', () => {
  const tree = read(triage)
  assert.deepEqual(essentials(named(tree, 'triage')), {
    id: 'triage',
    kind: 'agent',
    skill: 'mattpocock-skills:triage',
    changesFiles: false,
    grants: ['python'],
  })
  assert.deepEqual(essentials(named(tree, 'implement')), {
    id: 'implement',
    kind: 'agent',
    skill: 'mattpocock-skills:implement',
    changesFiles: true,
    grants: ['python', 'node', 'tests'],
  })
  assert.deepEqual(essentials(named(tree, 'ask')), {
    id: 'ask',
    kind: 'issue',
    comment: '{{ triage.comment }}',
  })
  assert.deepEqual(essentials(named(tree, 'approve')), {
    id: 'approve',
    kind: 'gate',
    message:
      '{{ task.title }}: triage says it is ready for an agent. Post the brief and implement it?',
    answers: ['go', 'no'],
  })
  assert.deepEqual(essentials(named(tree, 'tell-questions')), {
    id: 'tell-questions',
    kind: 'notify',
    message: '{{ task.title }}: triage has questions',
  })
  const decide = named(tree, 'decide')
  assert.equal(decide.kind === 'condition' && decide.value, 'approve.answer')
})

test('every Step and branch says where in the document it is', () => {
  const tree = read(triage)
  const document = parseDocument(triage)
  assert.deepEqual(tree.path, ['steps'])
  const label = named(tree, 'label-bug-ready')
  assert.deepEqual(label.path, [
    ...['steps', 1, 'cases', 'ready_for_agent', 1, 'cases', 'go', 0, 'cases', 'bug', 0],
  ])
  for (const step of all(tree)) {
    assert.equal(document.getIn([...step.path, 'id']), step.id)
    const source = triage.slice(...step.range)
    assert.match(source, new RegExp(`^\\{? ?id: ${step.id}\\b`))
  }
  const route = named(tree, 'route')
  assert.deepEqual(
    route.kind === 'condition' && route.branches.at(-1)?.path,
    ['steps', 1, 'otherwise'],
  )
})

test('only true and false are booleans, whatever a %YAML directive says', () => {
  const text = `%YAML 1.1
---
steps:
  - { id: ask, type: gate, message: on, answers: [yes, no, off] }
  - { id: work, type: agent, changes_files: False }
`
  const tree = read(text)
  assert.deepEqual(essentials(tree.steps[0]), {
    id: 'ask',
    kind: 'gate',
    message: 'on',
    answers: ['yes', 'no', 'off'],
  })
  assert.equal(tree.steps[1].kind === 'agent' && tree.steps[1].changesFiles, false)
})

test('what is not text is shown as it is written, and a case keeps its key for its path', () => {
  const tree = read(`steps:
  - id: route
    type: condition
    value: a.b
    cases:
      true: [{ id: one, type: notify, message: 010 }]
      1.50: []
    otherwise: []
`)
  const route = tree.steps[0]
  assert.equal(route.kind, 'condition')
  if (route.kind !== 'condition') return
  assert.deepEqual(
    route.branches.map((b) => [b.name, b.path]),
    [
      ['true', ['steps', 0, 'cases', true]],
      ['1.50', ['steps', 0, 'cases', 1.5]],
      ['otherwise', ['steps', 0, 'otherwise']],
    ],
  )
  const one = route.branches[0].steps[0]
  assert.equal(one.kind === 'notify' && one.message, '010')
})

test('a Step still to be filled in is shown with what it has', () => {
  const tree = read(`steps:
  - { id: a, type: agent }
  - id: c
    type: condition
    value:
    otherwise:
  - { id: i, type: issue }
  - { id: g, type: gate, message: "" }
`)
  assert.deepEqual(tree.steps.map(essentials), [
    { id: 'a', kind: 'agent', skill: null, changesFiles: true, grants: [] },
    {
      id: 'c',
      kind: 'condition',
      value: null,
      branches: [
        { path: ['steps', 1, 'otherwise'], name: 'otherwise', otherwise: true, steps: [] },
      ],
    },
    { id: 'i', kind: 'issue', comment: null },
    { id: 'g', kind: 'gate', message: '', answers: [] },
  ])
})

test('aliases are followed to what they repeat', () => {
  const tree = read(`steps:
  - { id: a, type: gate, message: &m Go?, answers: &yn [yes, no] }
  - { id: b, type: gate, message: *m, answers: *yn }
`)
  assert.deepEqual(essentials(tree.steps[1]), {
    id: 'b',
    kind: 'gate',
    message: 'Go?',
    answers: ['yes', 'no'],
  })
})

const refused = (text: string): string => {
  const reading = readStepTree(text)
  assert.equal(reading.tree, null)
  return reading.reason!
}

test('a file that is not YAML is not shown as a tree, saying where', () => {
  assert.match(refused('steps: [\n'), /^The file can't be read as YAML \(line 2\): /)
  assert.match(refused('a: 1\n---\nb: 2\n'), /^The file can't be read as YAML \(line 2\): /)
  assert.match(
    refused('steps: [{ id: a, type: notify, message: *nope }]\n'),
    /^The file can't be read as YAML: .*nope/,
  )
})

test('a key written twice, which cdeck accepts, is left to the YAML view', () => {
  assert.equal(
    refused('steps: []\nname: a\nname: b\n'),
    'A key is written twice in one mapping (line 3), which only the YAML view can edit.',
  )
})

test('a merge key, which cdeck accepts, is left to the YAML view', () => {
  assert.equal(
    refused(`grants:
  base: &base { domains: [a] }
  more:
    <<: *base
steps: []
`),
    'The file uses a `<<` merge key (line 4), which only the YAML view can edit.',
  )
  // Quoted, it is an ordinary key.
  read('"<<": 1\nsteps: []\n')
})

test('a file that is not the shape of a Workflow is not shown as a tree', () => {
  const cases: [string, string][] = [
    ['', 'The file is not a mapping.'],
    ['- a\n', 'The file is not a mapping.'],
    ['name: a\n', '`steps` is not a list.'],
    ['steps: soon\n', '`steps` is not a list.'],
    ['steps: [soon]\n', '`steps[0]` is not a mapping.'],
    ['steps: [{ type: gate }]\n', '`steps[0].id` is missing.'],
    ['steps: [{ id: [a], type: gate }]\n', '`steps[0].id` is not a single value.'],
    ['steps: [{ id: a }]\n', '`steps[0].type` is not a kind of Step.'],
    ['steps: [{ id: a, type: loop }]\n', '`steps[0].type` is not a kind of Step.'],
    [
      'steps: [{ id: a, type: agent, grants: python }]\n',
      '`steps[0].grants` is not a list.',
    ],
    [
      'steps: [{ id: a, type: agent, changes_files: no }]\n',
      '`steps[0].changes_files` is not true or false.',
    ],
    [
      'steps: [{ id: a, type: notify, message: { b: c } }]\n',
      '`steps[0].message` is not a single value.',
    ],
    ['steps: [{ id: a, type: condition, cases: [] }]\n', '`steps[0].cases` is not a mapping.'],
    [
      'steps: [{ id: a, type: condition, cases: { x: [{ id: b }] } }]\n',
      '`steps[0].cases.x[0].type` is not a kind of Step.',
    ],
    ['steps: &s [{ id: a, type: condition, otherwise: *s }]\n', '`steps[0].otherwise` contains itself.'],
  ]
  for (const [text, reason] of cases) assert.equal(refused(text), reason, text)
})

test('nesting too deep to read is said, not thrown', () => {
  assert.match(refused(`steps: ${'['.repeat(20000)}`), /./)
})

test('a Model step is a kind of Step, with the Backend it names', () => {
  const tree = read(`steps:
  - { id: size, type: model, backend: laptop }
  - { id: bare, type: model }
`)
  assert.deepEqual(tree.steps.map(essentials), [
    { id: 'size', kind: 'model', backend: 'laptop', model: null },
    { id: 'bare', kind: 'model', backend: null, model: null },
  ])
})

const breakdown = readFileSync(
  new URL('../../../docs/workflows/breakdown.yaml', import.meta.url),
  'utf8',
)

test('Delegate, Join and Combine steps are read with what they name', () => {
  const tree = read(`steps:
  - { id: d, type: delegate, tasks: make, workflow: implement, approved_by: ok }
  - { id: j, type: join, delegate: d }
  - { id: c, type: combine, join: j }
  - { id: bare, type: combine }
`)
  assert.deepEqual(
    tree.steps.map(essentials),
    [
      { id: 'd', kind: 'delegate', tasks: 'make', workflow: 'implement', approvedBy: 'ok' },
      { id: 'j', kind: 'join', delegate: 'd' },
      { id: 'c', kind: 'combine', join: 'j' },
      { id: 'bare', kind: 'combine', join: null },
    ],
  )
})

test('the Breakdown Workflow, with its Delegate and Join steps, is read', () => {
  const kinds = all(read(breakdown)).map((step) => step.kind)
  assert.ok(kinds.includes('delegate'))
  assert.ok(kinds.includes('join'))
})

test('a Gate reads the names of answers written as objects, and where each name is written', () => {
  const tree = read(`steps:
  - id: g
    type: gate
    message: Go?
    answers:
      - go
      - { answer: no, does: Nothing is written }
`)
  const gate = tree.steps[0]
  assert.equal(gate.kind === 'gate' && gate.answers.join(), 'go,no')
  assert.deepEqual(gate.kind === 'gate' && gate.answerPaths, [
    ['steps', 0, 'answers', 0],
    ['steps', 0, 'answers', 1, 'answer'],
  ])
})

test('a Gate answer with no name is unreadable as a name, and reads as empty', () => {
  const tree = read(`steps:
  - { id: g, type: gate, message: Go?, answers: [{ does: x }] }
`)
  assert.equal(tree.steps[0].kind === 'gate' && tree.steps[0].answers[0], '')
})

test('a Merge step is read, so that a file with one opens in the tree', () => {
  const tree = read(`steps:
  - { id: work, type: agent }
  - { id: land, type: merge }
`)
  assert.deepEqual(tree.steps.map(essentials), [
    { id: 'work', kind: 'agent', skill: null, changesFiles: true, grants: [] },
    { id: 'land', kind: 'merge' },
  ])
})

test('a Combine step is read with whether an Agent may resolve its Conflicts', () => {
  const tree = read(`steps:
  - { id: a, type: combine, join: j, resolve: {} }
  - { id: b, type: combine, join: j }
`)
  assert.deepEqual(tree.steps.map(essentials), [
    { id: 'a', kind: 'combine', join: 'j', resolve: true },
    { id: 'b', kind: 'combine', join: 'j' },
  ])
})
