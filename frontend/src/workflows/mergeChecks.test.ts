import assert from 'node:assert/strict'
import { readFileSync } from 'node:fs'
import { test } from 'node:test'
import { setFixChecks } from './mergeStep.ts'
import { stepCard } from './stepCard.ts'
import { namingFields, renameStepId } from './stepRename.ts'
import { readStepTree } from './stepTree.ts'
import { type Edit, editYaml } from './yamlEdit.ts'

const schema = JSON.parse(
  readFileSync(new URL('../../../backend/src/cdeck/workflows/schema.json', import.meta.url), 'utf8'),
)

const FILE = `version: 1
projects: [alpha]
steps:
  - id: look
    type: agent
    prompt: Look.
  - id: prove
    type: agent
    prompt: Prove.
  - id: ship
    type: merge
    reviewed: [look.verdict, {value: prove.result, in: [ok]}]
    tested: prove.result
`

const card = (text: string) => stepCard(readStepTree(text).tree!.steps[2])

function edited(edits: Edit[]): string {
  const made = editYaml(FILE, ...edits)
  assert.ok('text' in made, JSON.stringify(made))
  return made.text!
}

test('a Merge step card says what reviews and tests the work', () => {
  assert.deepEqual(card(FILE).facts, [
    { label: 'Reviewed by', value: 'look.verdict, prove.result is ok' },
    { label: 'Tested by', value: 'prove.result' },
  ])
  assert.deepEqual(card(FILE).more, [])
})

test('an edit of other fields keeps reviewed and tested', () => {
  const text = edited([setFixChecks(['steps', 2], true)])
  assert.ok(text.includes('fix_checks'))
  assert.deepEqual(card(text).facts, card(FILE).facts)
})

test('renaming a Step follows the names in reviewed and tested', () => {
  const naming = namingFields(schema)
  for (const [from, to] of [['look', 'judge'], ['prove', 'suite']]) {
    const edits = renameStepId(FILE, from, to, naming)
    assert.ok(Array.isArray(edits), String(edits))
    const text = edited(edits)
    assert.ok(!new RegExp(`\\b${from}\\b\\.`).test(text), text)
    assert.ok(text.includes(`${to}.`), text)
  }
})
