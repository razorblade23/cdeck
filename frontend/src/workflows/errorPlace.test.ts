import assert from 'node:assert/strict'
import { test } from 'node:test'
import { branchHolds, placeError, type ErrorLocation } from './errorPlace.ts'
import { readStepTree } from './stepTree.ts'

const tree = readStepTree(`
steps:
  - {id: triage, type: agent}
  - id: route
    type: condition
    value: triage.outcome
    cases:
      b.c d: []
      2:
        - {id: tell, type: notify, message: Hi}
        - id: again
          type: condition
          value: x.y
          cases: {k: []}
          otherwise:
            - {id: deep, type: notify}
    otherwise:
      - {id: last, type: notify}
`).tree!

const place = (step: ErrorLocation['step'], ...field: (string | number)[]) =>
  placeError(tree, 'Wrong.', { step, field })

const placedAt = (step: ErrorLocation['step']) => place(step).step?.id

test('an error is placed at the Step its location names', () => {
  assert.equal(placedAt([0]), 'triage')
  assert.equal(placedAt([1]), 'route')
})

test('a branch is told by its place among the cases, whatever its name', () => {
  assert.equal(placedAt([1, 1, 0]), 'tell')
  assert.equal(placedAt([1, 'otherwise', 0]), 'last')
  assert.equal(placedAt([1, 1, 1, 'otherwise', 0]), 'deep')
})

test('the error and the field it is about come with the Step', () => {
  const placed = place([1, 1, 0], 'message')
  assert.equal(placed.message, 'Wrong.')
  assert.deepEqual(placed.field, ['message'])
  assert.equal(placed.step?.id, 'tell')
})

test('an error that is about no Step of the tree stays at the top', () => {
  for (const location of [
    null,
    undefined,
    { step: null, field: ['projects', 0] },
    { step: [2], field: [] },
    { step: [1, 5, 0], field: [] },
    { step: [0, 0, 0], field: [] },
    { step: [0, 'otherwise', 0], field: [] },
  ] satisfies (ErrorLocation | null | undefined)[]) {
    assert.deepEqual(placeError(tree, 'Wrong.', location), {
      message: 'Wrong.',
      step: null,
      field: location?.field ?? [],
    })
  }
})

test('the branches on the way to the Step are known to hold it', () => {
  const { step } = place([1, 1, 1, 'otherwise', 0])
  const route = tree.steps[1]
  assert.equal(route.kind, 'condition')
  if (route.kind !== 'condition') return
  assert.deepEqual(
    route.branches.map((branch) => branchHolds(branch, step!)),
    [false, true, false],
  )
})
