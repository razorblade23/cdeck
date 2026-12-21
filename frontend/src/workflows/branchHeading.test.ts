import assert from 'node:assert/strict'
import { test } from 'node:test'
import { branchHeading, stepCountText, type HeadingPart } from './branchHeading.ts'
import { readStepTree, type TreeStep } from './stepTree.ts'

const condition = (steps: string) => {
  const step = readStepTree(`steps:\n${steps}`).tree!.steps[0] as Extract<TreeStep, { kind: 'condition' }>
  assert.equal(step.kind, 'condition')
  return step
}

/** A heading as read aloud, with its code in backticks. */
const said = (parts: HeadingPart[]) => parts.map((p) => (p.code ? `\`${p.text}\`` : p.text)).join('')

test('a branch heading says what the Condition tests, and the last one says otherwise', () => {
  const c = condition(`
  - id: decide
    type: condition
    value: brief.outcome
    cases:
      done: [{ id: a, type: notify, message: Hi }]
      blocked: []
    otherwise: []
`)
  assert.deepEqual(
    c.branches.map((b) => said(branchHeading(c.value, b))),
    ['`brief.outcome` is `done`', '`brief.outcome` is `blocked`', 'Otherwise'],
  )
})

test('a branch of a Condition whose value is not set still names its case', () => {
  const c = condition(`
  - id: decide
    type: condition
    cases:
      done: []
    otherwise: []
`)
  assert.deepEqual(said(branchHeading(c.value, c.branches[0])), 'The value is `done`')
})

test('a folded branch counts every Step it holds, those of nested Conditions too', () => {
  const c = condition(`
  - id: decide
    type: condition
    value: a.b
    cases:
      one: [{ id: a, type: notify, message: Hi }]
      many:
        - { id: b, type: notify, message: Hi }
        - id: inner
          type: condition
          value: b.c
          cases:
            x: [{ id: c, type: notify, message: Hi }]
          otherwise: []
    otherwise: []
`)
  assert.deepEqual(c.branches.map(stepCountText), ['1 Step', '3 Steps', 'No Steps'])
})
