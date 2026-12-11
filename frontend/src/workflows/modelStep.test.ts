import assert from 'node:assert/strict'
import { test } from 'node:test'
import { editYaml } from './yamlEdit.ts'
import { backendChoices, readBackend, setBackend } from './modelStep.ts'

const FILE = 'steps:\n  - id: size\n    type: model\n    backend: local\n    output: {type: object}\n'
const PATH = ['steps', 0]

test('a Model step names its Backend, or none where it runs on Claude', () => {
  assert.equal(readBackend(FILE, PATH), 'local')
  assert.equal(readBackend('steps:\n  - {id: a, type: model}\n', PATH), null)
})

test('the picker lists Claude, then the Backends set in Settings', () => {
  assert.deepEqual(backendChoices(['laptop', 'box'], null), [
    { value: '', label: 'Claude' },
    { value: 'laptop', label: 'laptop' },
    { value: 'box', label: 'box' },
  ])
})

test('a Backend the file names that Settings does not have is still shown, as not set', () => {
  assert.deepEqual(backendChoices(['laptop'], 'gone').at(-1), {
    value: 'gone',
    label: 'gone (not set in Settings)',
  })
})

test('choosing a Backend writes it, and choosing Claude takes it out', () => {
  const bare = 'steps:\n  - {id: a, type: model}\n'
  const chosen = editYaml(bare, setBackend(PATH, 'laptop')).text!
  assert.equal(readBackend(chosen, PATH), 'laptop')
  const back = editYaml(FILE, setBackend(PATH, '')).text!
  assert.equal(readBackend(back, PATH), null)
  assert.ok(!back.includes('backend'))
})
