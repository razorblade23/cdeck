import assert from 'node:assert/strict'
import { readFileSync } from 'node:fs'
import { test } from 'node:test'
import {
  addCase,
  caseRemovalWarning,
  conditionView,
  removeCase,
  renameCase,
  setValue,
} from './conditionEdits.ts'
import { addStep } from './stepOps.ts'
import { readStepTree, stepAt, type TreeStep } from './stepTree.ts'
import { type Edit, editYaml, type Path } from './yamlEdit.ts'

const triage = readFileSync(
  new URL('../../../docs/workflows/triage.yaml', import.meta.url),
  'utf8',
)

const edited = (text: string, edit: Edit): string => {
  const result = editYaml(text, edit)
  assert.equal(result.reason, null)
  return result.text!
}

/** The reference file with one stretch of it, found once, written otherwise. */
const triageWith = (written: string, instead: string): string => {
  assert.equal(triage.split(written).length, 2, `once in the file: ${written}`)
  return triage.replace(written, () => instead)
}

const condition = (text: string, path: Path) =>
  stepAt(readStepTree(text).tree!, path) as Extract<TreeStep, { kind: 'condition' }>

const ROUTE = ['steps', 1]
const DECIDE = ['steps', 1, 'cases', 'ready_for_agent', 1]
const CATEGORY = ['steps', 1, 'cases', 'needs_info', 0]

test('a Condition is offered the values it can read, and the choices of the one it reads', () => {
  const view = conditionView(triage, condition(triage, DECIDE))
  assert.deepEqual(view.values, ['triage.outcome', 'triage.category', 'approve.answer'])
  assert.deepEqual(view.choices, ['go', 'no'])
  assert.deepEqual(view.unused, [])
  const route = conditionView(triage, condition(triage, ROUTE))
  assert.deepEqual(route.unused, [])
  assert.deepEqual(route.choices?.slice(0, 2), ['ready_for_agent', 'needs_info'])
})

test('the choices of a value that no Condition may read are not known', () => {
  const text = triage.replace('value: approve.answer', () => 'value: approve.note')
  const view = conditionView(text, condition(text, DECIDE))
  assert.equal(view.choices, null)
  assert.deepEqual(view.unused, [])
})

test('the value a Condition reads is changed where it stands', () => {
  assert.equal(
    edited(triage, setValue(DECIDE, 'triage.category')),
    triageWith('value: approve.answer', 'value: triage.category'),
  )
})

test('a case is removed, and added again after the others, taking Steps as a block', () => {
  const removed = edited(triage, removeCase(condition(triage, CATEGORY).branches[1]))
  const enhancement =
    '            enhancement:\n              - { id: label-enhancement-info, type: issue, add: [enhancement] }\n'
  assert.equal(removed, triageWith(enhancement, ''))
  assert.deepEqual(conditionView(removed, condition(removed, CATEGORY)).unused, ['enhancement'])
  const added = edited(removed, addCase(CATEGORY, 'enhancement'))
  assert.equal(added, triageWith(enhancement, '            enhancement: []\n'))
  const filled = addStep(added, [...CATEGORY, 'cases', 'enhancement'], 0, 'notify')
  assert.equal(
    filled.text,
    triageWith(
      enhancement,
      '            enhancement:\n              - id: notify-1\n                type: notify\n' +
        '                message: ""\n',
    ),
  )
})

test('the first case of a new Condition makes `cases` a block', () => {
  const added = addStep(triage, ['steps'], 2, 'condition')
  const path = added.open!
  const one = edited(added.text!, addCase(path, 'true'))
  assert.equal(
    one,
    `${triage}  - id: condition-1\n    type: condition\n    value: ""\n    cases:\n      "true": []\n    otherwise: []\n`,
  )
  // And again once the last case is gone.
  assert.equal(edited(one, removeCase(condition(one, path).branches[0])), added.text)
  // A Condition written without `cases` gets them.
  assert.equal(
    edited('s:\n  - id: c\n', addCase(['s', 0], 'go')),
    's:\n  - id: c\n    cases:\n      go: []\n',
  )
})

test('a case is given another of the values, its Steps untouched', () => {
  const branch = condition(triage, DECIDE).branches[0]
  assert.equal(
    edited(triage, renameCase(branch, 'later')),
    triageWith('            go:\n', '            later:\n'),
  )
})

test('removing a case that has Steps is told first, and keeps their comments', () => {
  const route = condition(triage, ROUTE)
  assert.equal(
    caseRemovalWarning(route.branches[1]),
    'Remove the case ready_for_agent? The 8 Steps in it go with it.',
  )
  assert.equal(caseRemovalWarning(condition(triage, DECIDE).branches[1]), null)
  const removed = edited(triage, removeCase(route.branches[1]))
  assert.equal(removed.indexOf('id: approve'), -1)
  assert.ok(removed.includes('# "no" writes nothing to GitHub and the Run is Completed.'))
  assert.ok(removed.includes('      ready_for_human:\n        - id: tell-human\n'))
})
