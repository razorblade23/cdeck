import assert from 'node:assert/strict'
import { test } from 'node:test'
import { keptModelsLine, readKeepModel, setKeepModel } from './keepModel.ts'
import { setText } from './fieldEdits.ts'
import { editYaml } from './yamlEdit.ts'

const FILE = `steps:
  # The last look.
  - id: proofread
    type: agent
    model: haiku
    keep_model: true
`
const PATH = ['steps', 0]

test('a Step keeps its model only where the file says true', () => {
  assert.equal(readKeepModel(FILE, PATH), true)
  assert.equal(readKeepModel('steps:\n  - {id: a, type: agent}\n', PATH), false)
  assert.equal(readKeepModel('steps:\n  - {id: a, type: agent, keep_model: false}\n', PATH), false)
})

test('ticking writes the key, and unticking takes it out', () => {
  const bare = 'steps:\n  - id: a\n    type: model\n    model: haiku\n'
  const ticked = editYaml(bare, setKeepModel(PATH, true)).text!
  assert.equal(readKeepModel(ticked, PATH), true)
  assert.equal(editYaml(ticked, setKeepModel(PATH, false)).text, bare)
})

test('an edit of another field leaves the key and the file around it as they were', () => {
  const edited = editYaml(FILE, setText([...PATH, 'model'], 'opus', true)).text
  assert.equal(edited, FILE.replace('haiku', 'opus'))
})

test('the sheet names the Steps that keep their model once one is chosen', () => {
  const chosen = { agent: 'claude-code', model: 'opus' }
  assert.equal(
    keptModelsLine(chosen, ['review', 'suite']),
    'These steps keep their own model: review, suite.',
  )
  assert.equal(keptModelsLine(null, ['review']), null)
  assert.equal(keptModelsLine(chosen, []), null)
})
