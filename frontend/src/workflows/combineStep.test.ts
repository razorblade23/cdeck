import assert from 'node:assert/strict'
import { test } from 'node:test'
import { joinChoices, setJoin } from './combineStep.ts'
import { addStep } from './stepOps.ts'
import { readStepTree } from './stepTree.ts'
import { editYaml } from './yamlEdit.ts'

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
