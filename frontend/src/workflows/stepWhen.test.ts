import assert from 'node:assert/strict'
import { test } from 'node:test'
import { version1Warning } from './guardEdits.ts'
import { stepCard } from './stepCard.ts'
import { renameStepId } from './stepRename.ts'
import { readStepTree } from './stepTree.ts'
import { NAMING } from './testSchema.test.ts'
import { editYaml, type Edit } from './yamlEdit.ts'

const FILE = `version: 2
steps:
  - id: review
    type: model
    prompt: Review.
  - id: look
    type: agent
    prompt: Look.
    when: { value: review.page_check, in: [needed] }
  - id: tell
    type: notify
    message: Seen
    when: { value: polish.pass, in: [1, 2] }
`

const edited = (edits: Edit[]) => editYaml(FILE, ...edits).text

const cards = (text: string) => readStepTree(text).tree!.steps.map((step) => stepCard(step))

test('a card says when the Step runs, and keeps it out of More', () => {
  const [review, look, tell] = cards(FILE)

  assert.equal(review.when, null)
  assert.equal(look.when, 'Runs only when `review.page_check` is `needed`')
  assert.equal(tell.when, 'Runs only when `polish.pass` is `1` or `2`')
  assert.deepEqual(
    look.more.map((field) => field.label),
    ['prompt'],
  )
})

test('a card of a `when` that is not written out yet says so', () => {
  const [step] = cards('steps:\n  - { id: a, type: notify, message: x, when: {} }\n')

  assert.equal(step.when, 'Runs only when `a value` is a value')
})

test('editing another field leaves `when` as it was written', () => {
  const text = edited([{ op: 'set', path: ['steps', 1, 'prompt'], value: 'Look again.' }])

  assert.equal(text, FILE.replace('Look.', 'Look again.'))
})

test('renaming a Step follows it into `when`', () => {
  const edits = renameStepId(FILE, 'review', 'check', NAMING)
  assert.ok(Array.isArray(edits), String(edits))

  assert.ok(edited(edits)?.includes('value: check.page_check'))
})

test('a version 1 file with a `when` says it needs version 2', () => {
  const warning = version1Warning(FILE.replace('version: 2', 'version: 1'))

  assert.equal(warning, '2 Steps have a `when`, which version 1 refuses. Set version 2 or remove them.')
})
