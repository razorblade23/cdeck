import assert from 'node:assert/strict'
import { test } from 'node:test'
import { repeatHeading, stepCount, stepCountText, type HeadingPart } from './branchHeading.ts'
import { branchHolds, panelSlot, placeError } from './errorPlace.ts'
import { guardCount } from './guardEdits.ts'
import { readableValues } from './readableValues.ts'
import { addableKinds, fitsInBody, setMax, setUntilField, untilFields } from './repeatEdits.ts'
import { stepCard } from './stepCard.ts'
import { movePositions, moveStepTo } from './stepMove.ts'
import { addStep, deleteStep, deletionWarning, type AddableKind } from './stepOps.ts'
import { namingFields, renameStepId } from './stepRename.ts'
import { readStepTree, stepAt, stepById, type TreeStep } from './stepTree.ts'
import { SCHEMA } from './testSchema.test.ts'
import { editYaml } from './yamlEdit.ts'

const FILE = `version: 2
projects: [web]
steps:
  - id: start
    type: notify
    message: Go
  - id: polish
    type: repeat
    max: 2
    until:
      value: review.verdict
      in: [clean]
    steps:
      - id: review
        type: model
        prompt: Is it clean?
        output:
          type: object
          required: [verdict]
          properties:
            verdict: { type: string, enum: [clean, fix] }
      - id: decide
        type: condition
        value: review.verdict
        cases:
          fix:
            - { id: fix, type: agent, prompt: "Fix {{ review.verdict }}" }
        otherwise: []
  - id: done
    type: notify
    message: "{{ polish.pass }}"
`

const tree = readStepTree(FILE).tree!
const repeat = tree.steps[1] as Extract<TreeStep, { kind: 'repeat' }>
const said = (parts: HeadingPart[]) => parts.map((p) => (p.code ? `\`${p.text}\`` : p.text)).join('')

test('a Repeat is read with its max, its until and its body as the one branch, named steps', () => {
  assert.equal(repeat.kind, 'repeat')
  assert.equal(repeat.max, '2')
  assert.deepEqual(repeat.until, { value: 'review.verdict', in: ['clean'] })
  assert.equal(repeat.branches.length, 1)
  assert.equal(repeat.branches[0].name, 'steps')
  assert.deepEqual(repeat.branches[0].path, ['steps', 1, 'steps'])
  assert.deepEqual(repeat.branches[0].steps.map((s) => s.id), ['review', 'decide'])
  // The body, `max` and `until` are not left over for More.
  assert.deepEqual(repeat.fields.map((f) => f.key), ['max', 'until'])
})

test('the Steps in a body, and in a Condition of it, are found by id and by path', () => {
  assert.equal(stepById(tree, 'fix')?.id, 'fix')
  assert.equal(stepAt(tree, ['steps', 1, 'steps', 0])?.id, 'review')
  assert.equal(stepCount(repeat.branches[0]), 3)
  assert.equal(stepCountText(repeat.branches[0]), '3 Steps')
})

test('a Repeat with nothing written is read with what it has', () => {
  const empty = readStepTree('steps:\n  - { id: r, type: repeat }\n').tree!.steps[0] as typeof repeat
  assert.equal(empty.max, null)
  assert.deepEqual(empty.until, { value: null, in: [] })
  assert.deepEqual(empty.branches[0].steps, [])
})

test('the body is headed as a sentence of what ends the Repeat and how many Passes at most', () => {
  assert.equal(said(repeatHeading(repeat)), 'Repeat until `review.verdict` is `clean`, at most 2 times')
  const several = { ...repeat, until: { value: 'a.b', in: ['x', 'y'] }, max: '1' } as typeof repeat
  assert.equal(said(repeatHeading(several)), 'Repeat until `a.b` is one of `x`, `y`, at most 1 time')
  const bare = { ...repeat, until: { value: null, in: [] }, max: null } as typeof repeat
  assert.equal(said(repeatHeading(bare)), 'Repeat until a value, with no limit set')
})

test('the card of a Repeat leaves max and until to the check and the heading of its body', () => {
  const card = stepCard(repeat)
  assert.equal(card.kind, 'Repeat step')
  assert.deepEqual(card.facts, [])
  assert.deepEqual(card.more, [])
})

test('Add Step offers a Repeat only in a version 2 file, and in a body only what a body allows', () => {
  const all: AddableKind[] = ['agent', 'model', 'condition', 'repeat', 'issue', 'task', 'notify', 'gate', 'delegate', 'join', 'combine', 'merge']
  assert.ok(addableKinds(all, { version2: true, inRepeat: false }).includes('repeat'))
  assert.ok(!addableKinds(all, { version2: false, inRepeat: false }).includes('repeat'))
  assert.deepEqual(addableKinds(all, { version2: true, inRepeat: true }), [
    'agent',
    'model',
    'condition',
    'notify',
    'gate',
  ])
})

test('a Step fits in a body unless it, or a Step in its branches, is of a kind the body refuses', () => {
  assert.equal(fitsInBody(stepById(tree, 'decide')!), true)
  assert.equal(fitsInBody(stepById(tree, 'polish')!), false)
  const merge = readStepTree('steps:\n  - { id: m, type: merge }\n').tree!.steps[0]
  assert.equal(fitsInBody(merge), false)
  const hidden = readStepTree(
    'steps:\n  - id: c\n    type: condition\n    value: a.b\n    cases:\n      x:\n        - { id: m, type: merge }\n    otherwise: []\n',
  ).tree!.steps[0]
  assert.equal(fitsInBody(hidden), false)
})

test('until may name an enum field of a body Step, but not one inside a Condition of the body', () => {
  assert.deepEqual(untilFields(FILE, repeat), [{ name: 'review.verdict', values: ['clean', 'fix'] }])
  assert.deepEqual(setUntilField(['steps', 1], { name: 'review.verdict', values: ['clean', 'fix'] }), {
    op: 'set',
    path: ['steps', 1, 'until'],
    value: { value: 'review.verdict', in: ['clean'] },
  })
})

test('max and until are edited in place', () => {
  const result = editYaml(FILE, setMax(['steps', 1], 3))
  assert.ok(result.text)
  const max = (readStepTree(result.text!).tree!.steps[1] as typeof repeat).max
  assert.equal(max, '3')
})

test('a new Repeat is added with max and until to fill, and an empty body', () => {
  const added = addStep('version: 2\nprojects: [web]\nsteps: []\n', ['steps'], 0, 'repeat')
  assert.equal(added.reason, null)
  const step = readStepTree(added.text!).tree!.steps[0] as typeof repeat
  assert.equal(step.kind, 'repeat')
  assert.equal(step.id, 'repeat-1')
  assert.equal(step.max, '2')
  assert.deepEqual(step.branches[0].steps, [])
})

test('a Step is added into the body, and ids are unique across bodies', () => {
  const added = addStep(FILE, ['steps', 1, 'steps'], 2, 'notify')
  assert.equal(added.reason, null)
  assert.deepEqual(added.open, ['steps', 1, 'steps', 2])
  assert.equal(stepAt(readStepTree(added.text!).tree!, ['steps', 1, 'steps', 2])?.id, 'notify-1')
})

test('deleting a Repeat warns of the Steps in its body, deleting an empty one does not', () => {
  assert.match(deletionWarning(repeat)!, /3 Steps in it go with it/)
  const empty = readStepTree('steps:\n  - { id: r, type: repeat, steps: [] }\n').tree!.steps[0]
  assert.equal(deletionWarning(empty), null)
  assert.ok(deleteStep(FILE, ['steps', 1]).text)
})

test('an error in the body is placed on the body Step, and the card of the Repeat holds it', () => {
  const placed = placeError(tree, 'Wrong.', { step: [1, 'steps', 0], field: ['prompt'] })
  assert.equal(placed.step?.id, 'review')
  assert.deepEqual(placed.field, ['prompt'])
  const deep = placeError(tree, 'Wrong.', { step: [1, 'steps', 1, 0, 0], field: ['prompt'] })
  assert.equal(deep.step?.id, 'fix')
  assert.equal(branchHolds(repeat.branches[0], deep.step!), true)
  assert.equal(placeError(tree, 'Wrong.', { step: [0, 'steps', 0], field: [] }).step, null)
})

test('an error on max and until is shown in the Repeat panel, until down to its value or its list', () => {
  const on = (...field: (string | number)[]) =>
    panelSlot({ message: 'x', step: repeat, field })
  assert.deepEqual(on('max'), { path: ['steps', 1, 'max'], item: null })
  assert.deepEqual(on('until', 'value'), { path: ['steps', 1, 'until', 'value'], item: null })
  assert.deepEqual(on('until', 'in', 0), { path: ['steps', 1, 'until', 'in'], item: 0 })
  assert.equal(on('steps'), null)
})

test('a Step may be moved into a body only where it fits, and a Repeat into none', () => {
  const into = (path: (string | number)[]) =>
    movePositions(FILE, path).filter((place) => place.inRepeat).length
  assert.ok(into(['steps', 0]) > 0)
  assert.equal(into(['steps', 1]), 0)
  const place = movePositions(FILE, ['steps', 0]).find((p) => p.within?.repeat)
  assert.deepEqual(place?.within, { condition: 'polish', branch: 'steps', otherwise: false, repeat: true })
  const moved = moveStepTo(FILE, ['steps', 0], ['steps', 1, 'steps'], 0)
  assert.equal(moved.reason, null)
  const refused = moveStepTo(FILE, ['steps', 1], ['steps', 1, 'steps'], 0)
  assert.notEqual(refused.reason, null)
})

test('what a body Step makes is read by a later body Step and after the Repeat', () => {
  const inBody = readableValues(FILE, ['steps', 1, 'steps', 1, 'cases', 'fix', 0])
  assert.deepEqual(inBody.map((v) => `${v.step}.${v.field}`), ['review.verdict'])
  const after = readableValues(FILE, ['steps', 2])
  assert.deepEqual(after.map((v) => `${v.step}.${v.field}`), ['review.verdict'])
})

test('renaming a Step follows references into and out of a body, and until', () => {
  const naming = namingFields({
    $defs: { repeat: { properties: { until: { properties: { value: { 'x-names-step': true } } } } } },
  })
  const edits = renameStepId(FILE, 'review', 'check', naming)
  assert.ok(Array.isArray(edits))
  const written = editYaml(FILE, ...(edits as never[])).text!
  assert.match(written, /value: check\.verdict/)
  assert.match(written, /Fix \{\{ check\.verdict \}\}/)
  assert.match(written, /id: check/)
})

test('Guards inside a body are counted for a version 1 file', () => {
  const text = FILE.replace(
    '      - id: decide',
    '      - id: gated\n        type: model\n        guard: { when: { a: [b] }, otherwise: Stopped }\n      - id: decide',
  )
  assert.equal(guardCount(text), 1)
})

test('until may not name a field of a description step', () => {
  const text = FILE.replace('prompt: Is it clean?\n', 'prompt: Is it clean?\n        pull_request: { body: verdict }\n')
  const marked = readStepTree(text).tree!.steps[1] as Extract<TreeStep, { kind: 'repeat' }>
  assert.deepEqual(untilFields(text, marked), [])
})

const LISTED = FILE.replace(
  `    until:
      value: review.verdict
      in: [clean]
`,
  `    until:
      - { value: review.verdict, in: [clean] }
      - { value: fix.verdict, in: [ok, fine] }
    last_pass: check_only
`,
)
const listedRepeat = (text: string) => stepById(readStepTree(text).tree!, 'polish') as typeof repeat

test('a list in until is read clause by clause, with last_pass, and nothing of it is left for More', () => {
  const read = listedRepeat(LISTED)
  assert.deepEqual(read.untilList, [
    { value: 'review.verdict', in: ['clean'] },
    { value: 'fix.verdict', in: ['ok', 'fine'] },
  ])
  assert.equal(read.lastPass, 'check_only')
  assert.equal(repeat.untilList, null)
  assert.equal(repeat.lastPass, null)
  assert.deepEqual(stepCard(read).more, [])
})

test('the heading of a Repeat says each clause of a list and what the last Pass does', () => {
  assert.equal(
    said(repeatHeading(listedRepeat(LISTED))),
    'Repeat until `review.verdict` is `clean` and `fix.verdict` is one of `ok`, `fine`, at most 2 times; the last Pass ends at the check',
  )
  assert.equal(
    said(repeatHeading({ ...repeat, lastPass: 'check_only' })),
    'Repeat until `review.verdict` is `clean`, at most 2 times; the last Pass ends at the check',
  )
  const empty = listedRepeat(LISTED.replace(/ {6}- \{ value.*\n/g, '').replace('until:', 'until: []'))
  assert.equal(said(repeatHeading(empty)), 'Repeat until a value, at most 2 times; the last Pass ends at the check')
})

test('editing max, or renaming a Step a list names, keeps the list and last_pass', () => {
  const more = editYaml(LISTED, setMax(['steps', 1], 3))
  assert.deepEqual(listedRepeat(more.text!).untilList, listedRepeat(LISTED).untilList)
  assert.equal(listedRepeat(more.text!).lastPass, 'check_only')

  const naming = namingFields(SCHEMA)
  const edits = renameStepId(LISTED, 'review', 'look', naming)
  assert.ok(Array.isArray(edits), String(edits))
  const renamed = listedRepeat(editYaml(LISTED, ...edits).text!)
  assert.deepEqual(renamed.untilList!.map((clause) => clause.value), ['look.verdict', 'fix.verdict'])
  assert.equal(renamed.lastPass, 'check_only')
})

test('an error in a clause of a list is shown at until in the Repeat panel', () => {
  const tree = readStepTree(LISTED).tree!
  const placed = placeError(tree, 'Wrong.', { step: [1], field: ['until', 1, 'value'] })
  assert.deepEqual(panelSlot(placed)?.path, ['steps', 1, 'until'])
})
