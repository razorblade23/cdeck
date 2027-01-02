import assert from 'node:assert/strict'
import { test } from 'node:test'
import { errorAt, placeError } from './errorPlace.ts'
import { chooseItem } from './fieldEdits.ts'
import {
  FILTERED_CATEGORIES,
  readNoteSettings,
  setCategory,
  setNarrowed,
  setSupersedes,
  WRITTEN_CATEGORIES,
} from './noteSettings.ts'
import { stepCard } from './stepCard.ts'
import { readStepTree } from './stepTree.ts'
import { editYaml } from './yamlEdit.ts'

const BARE = `steps:
  # The one step.
  - id: work
    type: agent
    prompt: Do it.
`
const TASK = `steps:
  - id: post
    type: task
    note: '{{ work.text }}'
`
const PATH = ['steps', 0]

const notesOf = (text: string) => readNoteSettings(text, PATH).notes

test('the Categories offered are those the file takes', () => {
  assert.deepEqual(FILTERED_CATEGORIES, [
    'plain',
    'spec',
    'brief',
    'decision',
    'research',
    'report',
    'triage',
    'continuation',
  ])
  assert.deepEqual(WRITTEN_CATEGORIES, ['spec', 'brief', 'decision', 'research', 'report', 'triage'])
})

test('narrowing starts from every Category, and undoing it leaves the file as it was', () => {
  assert.equal(notesOf(BARE), null)
  const narrowed = editYaml(BARE, setNarrowed(PATH, true)).text!
  assert.deepEqual(notesOf(narrowed), FILTERED_CATEGORIES)
  assert.equal(editYaml(narrowed, setNarrowed(PATH, false)).text, BARE)
})

test('unticking every Category leaves an empty list, not all Notes', () => {
  for (const written of ['    notes: [brief]\n', '    notes:\n      - brief\n']) {
    const text = BARE + written
    const edited = editYaml(text, ...chooseItem([...PATH, 'notes'], ['brief'], 'brief', false)).text!
    assert.deepEqual(notesOf(edited), [])
    const again = editYaml(edited, ...chooseItem([...PATH, 'notes'], [], 'spec', true)).text!
    assert.deepEqual(notesOf(again), ['spec'])
  }
})

test('a Category and supersedes are written, and read back', () => {
  const edited = editYaml(TASK, ...setCategory(PATH, 'brief'), setSupersedes(PATH, true)).text!
  assert.deepEqual(readNoteSettings(edited, PATH), {
    notes: null,
    category: 'brief',
    supersedes: true,
  })
  assert.equal(editYaml(edited, setSupersedes(PATH, false)).text, `${TASK}    category: brief\n`)
})

test('making the Note plain takes supersedes out with the Category', () => {
  const edited = editYaml(TASK, ...setCategory(PATH, 'spec'), setSupersedes(PATH, true)).text!
  assert.equal(editYaml(edited, ...setCategory(PATH, '')).text, TASK)
})

test('an error about one of the settings stands at its field', () => {
  for (const [text, field] of [
    [`${BARE}    notes: [memo]\n`, ['notes', 0]],
    [`${TASK}    supersedes: true\n`, ['category']],
  ] as const) {
    const error = placeError(readStepTree(text).tree!, 'No.', { step: [0], field: [...field] })
    assert.ok(errorAt(error, [...PATH, field[0]]))
  }
})

test('a Task step’s card says the Category of its Note and what it supersedes', () => {
  const text = `${TASK}    category: brief\n    supersedes: true\n`
  const facts = stepCard(readStepTree(text).tree!.steps[0]).facts
  assert.deepEqual(facts.slice(1), [
    { label: 'Category', value: 'Brief' },
    { label: 'Supersedes', value: 'Earlier Notes of this Category' },
  ])
})
