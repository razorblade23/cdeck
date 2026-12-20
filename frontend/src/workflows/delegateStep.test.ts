import assert from 'node:assert/strict'
import { test } from 'node:test'
import { offered, setDelegateField, stepsBefore } from './delegateStep.ts'
import { addStep } from './stepOps.ts'
import { readStepTree } from './stepTree.ts'
import { editYaml } from './yamlEdit.ts'

const FILE = `steps:
  - { id: make, type: task }
  - { id: ask, type: gate, message: m, answers: [yes, no] }
  - id: route
    type: condition
    value: x
    cases:
      a:
        - { id: inner, type: gate, message: m, answers: [ok] }
    otherwise: []
  - id: d
    type: delegate
    tasks: make
    workflow: implement
    approved_by: ask
  - { id: late, type: task }
`

const tree = (text: string) => readStepTree(text).tree!

test('Task steps and Gates before a Delegate step are offered, not those after or in a branch', () => {
  assert.deepEqual(stepsBefore(tree(FILE), ['steps', 3], 'task'), ['make'])
  assert.deepEqual(stepsBefore(tree(FILE), ['steps', 3], 'gate'), ['ask'])
})

test('a name the file has that is not offered is shown, as not listed', () => {
  assert.deepEqual(offered(['a'], 'b'), [
    { value: 'a', listed: true },
    { value: 'b', listed: false },
  ])
  assert.deepEqual(offered(['a'], ''), [{ value: 'a', listed: true }])
})

test('a field is written on its own, keeping comments and the rest', () => {
  const text = FILE.replace('workflow: implement', 'workflow: implement # which\n    # kept')
  const made = editYaml(text, setDelegateField(['steps', 3], 'approved_by', 'inner')).text!
  assert.equal(made, text.replace('approved_by: ask', 'approved_by: inner'))
})

test('Delegate is added with its three fields empty', () => {
  const added = addStep('steps: []\n', ['steps'], 0, 'delegate')
  assert.equal(added.reason, null)
  assert.match(added.text!, /id: delegate-1\n {4}type: delegate\n {4}tasks: ""\n {4}workflow: ""\n {4}approved_by: ""\n/)
})

test('a field under an anchor or alias is refused with a pointer to the YAML view', () => {
  const text = `steps:
  - &d { id: d, type: delegate, tasks: make, workflow: w, approved_by: ask }
  - *d
`
  const result = editYaml(text, setDelegateField(['steps', 1], 'tasks', 'other'))
  assert.equal(result.text, null)
  assert.match(result.reason!, /YAML view/)
})

test('Join is added with its delegate empty', () => {
  const added = addStep('steps: []\n', ['steps'], 0, 'join')
  assert.equal(added.reason, null)
  assert.match(added.text!, /id: join-1\n {4}type: join\n {4}delegate: ""\n/)
})

test('only Delegate steps before a Join are offered to it', () => {
  const text = `steps:
  - { id: d1, type: delegate }
  - id: route
    type: condition
    value: x
    cases:
      a:
        - { id: d2, type: delegate }
    otherwise: []
  - { id: j, type: join, delegate: d1 }
  - { id: d3, type: delegate }
`
  assert.deepEqual(stepsBefore(tree(text), ['steps', 2], 'delegate'), ['d1'])
})

test('a Join names its Delegate step on its own, keeping comments', () => {
  const text = `steps:
  - { id: d, type: delegate } # first
  - id: j # waits
    type: join
    delegate: ""
`
  const made = editYaml(text, setDelegateField(['steps', 1], 'delegate', 'd')).text!
  assert.equal(made, text.replace('delegate: ""', 'delegate: "d"'))
})

test('a Join under an anchor is refused with a pointer to the YAML view', () => {
  const text = `steps:
  - { id: d, type: delegate }
  - &j { id: j, type: join, delegate: d }
  - *j
`
  const result = editYaml(text, setDelegateField(['steps', 2], 'delegate', 'x'))
  assert.equal(result.text, null)
  assert.match(result.reason!, /YAML view/)
})
