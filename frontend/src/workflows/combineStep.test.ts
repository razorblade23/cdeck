import assert from 'node:assert/strict'
import { test } from 'node:test'
import { chooseGrant, setLimit } from './agentStep.ts'
import {
  joinChoices,
  readResolve,
  resolvePath,
  setJoin,
  setResolve,
  setResolveAgent,
} from './combineStep.ts'
import { setText } from './fieldEdits.ts'
import { addStep } from './stepOps.ts'
import { readStepTree } from './stepTree.ts'
import { type Edit, editYaml } from './yamlEdit.ts'

const tree = (text: string) => readStepTree(text).tree!

const FILE = `steps:
  - { id: d, type: delegate, tasks: make, workflow: implement, approved_by: ok }
  - { id: j1, type: join, delegate: d }
  - id: route
    type: condition
    value: x
    cases:
      a:
        - { id: inner, type: join, delegate: d }
        - { id: c-inner, type: combine, join: inner }
    otherwise:
      - { id: other, type: combine }
  - { id: j2, type: join, delegate: d }
  - { id: after, type: combine }
  - { id: j3, type: join, delegate: d }
`

test('a Combine step is offered the Joins before it on every path', () => {
  const t = tree(FILE)
  // After the Condition: j1 and j2 are certain, the Join inside a case is not, j3 is later.
  assert.deepEqual(joinChoices(t, ['steps', 4]), ['j1', 'j2'])
  // Inside the case: the Join earlier in its own list counts, and those of the enclosing list.
  assert.deepEqual(joinChoices(t, ['steps', 2, 'cases', 'a', 1]), ['j1', 'inner'])
  // In otherwise: not the Join of a sibling branch.
  assert.deepEqual(joinChoices(t, ['steps', 2, 'otherwise', 0]), ['j1'])
})

test('with no Join before it a Combine step is offered none', () => {
  assert.deepEqual(joinChoices(tree('steps:\n  - { id: c, type: combine }\n'), ['steps', 0]), [])
})

test('choosing a Join writes join: into the Combine step', () => {
  const written = editYaml(FILE, setJoin(['steps', 4], 'j1')).text!
  const step = tree(written).steps[4]
  assert.equal(step.kind === 'combine' && step.join, 'j1')
  assert.equal(written, FILE.replace('{ id: after, type: combine }', '{ id: after, type: combine, join: j1 }'))
})

test('a Combine step is added with an empty join', () => {
  const text = 'steps:\n  - { id: j, type: join, delegate: d }\n'
  const added = addStep(text, ['steps'], 1, 'combine')
  assert.equal(added.text, `${text}  - id: combine-1\n    type: combine\n    join: ""\n`)
})

const COMBINE = ['steps', 1]
const RESOLVE = resolvePath(COMBINE)

const edited = (text: string, ...edits: Edit[]): string => {
  const result = editYaml(text, ...edits)
  assert.equal(result.reason, null)
  return result.text!
}

/** A file whose Combine step ends in this, between comments and a Step that must stay as written. */
const combining = (resolve: string) => `# Mine.
grants:
  net: { domains: [a.example] }   # the registry
  docs: {}
steps:
  - { id: j, type: join, delegate: d }
  # Gathers the work.
  - id: c
    type: combine
    join: j   # waits
${resolve}  - { id: n, type: notify, message: 'Done' }
`

test('resolve: is turned on as {} and off again, keeping the rest of the file', () => {
  const on = edited(combining(''), setResolve(COMBINE, true))
  assert.equal(on, combining('    resolve: {}\n'))
  assert.equal(edited(on, setResolve(COMBINE, false)), combining(''))
  const set = combining('    resolve:\n      model: opus\n      grants: [net]\n')
  assert.equal(edited(set, setResolve(COMBINE, false)), combining(''))
})

test('an empty resolve: is neither on nor off, and turning it on writes {}', () => {
  const bare = combining('    resolve:\n')
  assert.equal(readResolve(bare, COMBINE), null)
  assert.equal(edited(bare, setResolve(COMBINE, true)), combining('    resolve: {}\n'))
})

test('each setting of resolve: is written, and {} is left once none is set', () => {
  const none = combining('    resolve: {}\n')
  const settings: [Edit[], string, (text: string) => Edit[]][] = [
    [
      chooseGrant(none, RESOLVE, 'net', true),
      '{ grants: [net] }',
      (text) => chooseGrant(text, RESOLVE, 'net', false),
    ],
    [
      [setLimit(none, RESOLVE, 'minutes', 10)],
      '{ limits: { minutes: 10 } }',
      (text) => [setLimit(text, RESOLVE, 'minutes', null)],
    ],
    [
      [setResolveAgent(COMBINE, 'codex')],
      '{ agent: codex }',
      () => [setResolveAgent(COMBINE, '')],
    ],
    [
      [setText([...RESOLVE, 'model'], 'opus', true)],
      '{ model: opus }',
      () => [setText([...RESOLVE, 'model'], '', true)],
    ],
  ]
  for (const [edits, written, undo] of settings) {
    const text = edited(none, ...edits)
    assert.equal(text, combining(`    resolve: ${written}\n`))
    assert.equal(edited(text, ...undo(text)), none)
  }
  // As a block too.
  const block = combining('    resolve:\n      limits:\n        usd: 2\n')
  assert.equal(edited(block, setLimit(block, RESOLVE, 'usd', null)), none)
})

test('the settings of resolve: are read, with the limits its Agent takes', () => {
  const limitsOf = (text: string) => readResolve(text, COMBINE)!.limits.map(({ limit }) => limit)
  assert.equal(readResolve(combining(''), COMBINE), null)
  assert.deepEqual(readResolve(combining('    resolve: {}\n'), COMBINE), {
    grants: [],
    definedGrants: ['net', 'docs'],
    limits: [
      { limit: 'minutes', value: null },
      { limit: 'usd', value: null },
      { limit: 'turns', value: null },
    ],
    defaultLimits: '30 minutes and 5 USD',
    agent: null,
    fileAgent: 'Claude Code',
    model: null,
  })
  const codex = combining(
    '    resolve: { agent: codex, grants: [net], limits: { tokens: 5 }, model: gpt }\n',
  )
  const found = readResolve(codex, COMBINE)!
  assert.deepEqual([found.agent, found.grants, found.model], ['codex', ['net'], 'gpt'])
  assert.deepEqual(found.limits, [
    { limit: 'minutes', value: null },
    { limit: 'tokens', value: '5' },
  ])
  // With none of its own the Agent is the file's.
  assert.deepEqual(limitsOf(`agent: codex\n${combining('    resolve: {}\n')}`), [
    'minutes',
    'tokens',
  ])
  // A limit the Agent doesn't take is shown where the file gives it, to be taken out.
  assert.deepEqual(limitsOf(combining('    resolve: { limits: { tokens: 5 } }\n')), [
    'minutes',
    'usd',
    'turns',
    'tokens',
  ])
})

const DELEGATE = ['steps', 0]

/** A file whose Delegate step ends in this. */
const delegating = (resolve: string) => `steps:
  - id: d
    type: delegate
    tasks: t
    workflow: w
    approved_by: g
${resolve}  - { id: j, type: join, delegate: d }
`

test('a Delegate step writes resolve: as a Combine step does, and reads it back', () => {
  const on = edited(delegating(''), setResolve(DELEGATE, true))
  assert.equal(on, delegating('    resolve: {}\n'))
  const set = edited(on, setResolveAgent(DELEGATE, 'codex'))
  assert.equal(set, delegating('    resolve: { agent: codex }\n'))
  assert.equal(readResolve(set, DELEGATE)?.agent, 'codex')
  assert.equal(edited(set, setResolve(DELEGATE, false)), delegating(''))
  assert.equal(readResolve(delegating(''), DELEGATE), null)
})
