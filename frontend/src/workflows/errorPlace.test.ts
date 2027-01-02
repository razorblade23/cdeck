import assert from 'node:assert/strict'
import { test } from 'node:test'
import { branchHolds, errorAt, type ErrorLocation, panelSlot, placeError } from './errorPlace.ts'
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
    { step: [2], field: ['grants', 0] },
    { step: [1, 5, 0], field: [] },
    { step: [0, 0, 0], field: [] },
    { step: [0, 'otherwise', 0], field: [] },
  ] satisfies (ErrorLocation | null | undefined)[]) {
    assert.deepEqual(placeError(tree, 'Wrong.', location), {
      message: 'Wrong.',
      step: null,
      // The field of a Step that isn't found is not taken for one of the file's own.
      field: location && !location.step ? location.field : [],
    })
  }
})

test('a Condition has fields for its value and its cases, a case by its place', () => {
  assert.deepEqual(panelSlot(place([1], 'value')), {
    path: ['steps', 1, 'value'],
    item: null,
  })
  assert.deepEqual(panelSlot(place([1], 'cases', 1)), { path: ['steps', 1, 'cases'], item: 1 })
  assert.equal(panelSlot(place([1], 'otherwise')), null)
})

/** The settings field for an error about no Step, and the item in it. */
const setting = (...field: (string | number)[]) => {
  const slot = panelSlot(place(null, ...field))
  return slot && [slot.path, slot.item]
}

test('an error about the name, Projects, Trigger or a Grant is shown at that setting', () => {
  assert.deepEqual(setting('name'), [['name'], null])
  assert.deepEqual(setting('projects', 1), [['projects'], 1])
  assert.deepEqual(setting('trigger'), [['trigger'], null])
  assert.deepEqual(setting('trigger', 'label'), [['trigger', 'label'], null])
  assert.deepEqual(setting('trigger', 'other'), [['trigger'], 'other'])
  assert.deepEqual(setting('grants'), [['grants'], null])
  assert.deepEqual(setting('grants', 'g'), [['grants', 'g'], null])
  assert.deepEqual(setting('grants', 'g', 'read', 1), [['grants', 'g', 'read'], 1])
  assert.deepEqual(setting('grants', 'g', 'command_minutes'), [
    ['grants', 'g', 'command_minutes'],
    null,
  ])
  assert.deepEqual(setting('grants', 'g', 'env'), [['grants', 'g'], 'env'])
})

test("an error about one of a Grant's caches is shown at its field, and only there", () => {
  const list = ['grants', 'rust', 'caches']
  const entry = [...list, 'CARGO_HOME']
  assert.deepEqual(setting(...entry), [entry, null])
  assert.deepEqual(setting(...list), [list, null])

  const one = place(null, ...entry)
  assert.deepEqual(errorAt(one, entry), { item: null })
  for (const other of [list, ['grants', 'rust'], ['grants'], [...list, 'GOPATH']]) {
    assert.equal(errorAt(one, other), null)
  }
  const whole = place(null, ...list)
  assert.deepEqual(errorAt(whole, list), { item: null })
  assert.equal(errorAt(whole, entry), null)
  assert.equal(errorAt(whole, ['grants', 'rust']), null)
})

test('an error about the file or its list of Steps is at no setting', () => {
  assert.equal(setting(), null)
  assert.equal(setting('steps'), null)
  assert.equal(setting('version'), null)
  assert.equal(panelSlot(place([9], 'grants', 0)), null)
})

const tell = ['steps', 1, 'cases', 2, 0]

test('one field of the panel is given the error, with what is left of it inside', () => {
  const placed = place([1, 1, 0], 'message')
  assert.deepEqual(errorAt(placed, [...tell, 'message']), { item: null })
  assert.equal(errorAt(placed, [...tell, 'add']), null)
  assert.equal(errorAt(placed, ['steps', 0, 'message']), null)
  // The Condition that holds the Step has no part in it.
  assert.equal(errorAt(placed, ['steps', 1, 'message']), null)
  assert.equal(errorAt(place(null, 'message'), [...tell, 'message']), null)
  assert.equal(errorAt(null, [...tell, 'message']), null)
})

/** The panel's field for an error of the Agent step, from the Step, and the item in it. */
const shown = (...field: (string | number)[]) => {
  const slot = panelSlot(place([0], ...field))
  return slot && [slot.path.slice(2), slot.item]
}

test('an error is shown at the deepest field the panel has for it, and only there', () => {
  assert.deepEqual(shown('prompt'), [['prompt'], null])
  assert.deepEqual(shown('grants', 1), [['grants'], 1])
  assert.deepEqual(shown('limits'), [['limits'], null])
  assert.deepEqual(shown('limits', 'turns'), [['limits', 'turns'], null])
  assert.deepEqual(shown('output', 'type'), [['output'], 'type'])
  assert.deepEqual(shown('output', 'properties'), [['output'], 'properties'])
  assert.deepEqual(shown('output', 'properties', 'a.b'), [['output', 'properties', 'a.b'], null])
  assert.deepEqual(shown('fails_on'), [['fails_on'], null])
  assert.deepEqual(shown('fails_on', 'outcome', 0), [['fails_on', 'outcome'], 0])
  assert.deepEqual(shown('ask', 'when'), [['ask'], 'when'])
  assert.deepEqual(shown('ask', 'when', 'outcome'), [['ask', 'when', 'outcome'], null])
  assert.deepEqual(shown('ask', 'questions'), [['ask', 'questions'], null])
  assert.deepEqual(shown('assess'), [['assess'], null])
  assert.deepEqual(shown('assess', 'when'), [['assess'], 'when'])
  assert.deepEqual(shown('assess', 'when', 'outcome'), [['assess', 'when', 'outcome'], null])
  assert.deepEqual(shown('assess', 'kind'), [['assess', 'kind'], null])
  assert.deepEqual(shown('assess', 'reason'), [['assess', 'reason'], null])
  assert.deepEqual(shown('assess', 'overlaps'), [['assess', 'overlaps'], null])
  assert.deepEqual(shown('assess', 'note'), [['assess', 'note'], null])
  assert.deepEqual(shown('assess', 'suggest'), [['assess'], 'suggest'])
  for (const key of ['value', 'reason', 'related']) {
    assert.deepEqual(shown('assess', 'suggest', key), [['assess', 'suggest', key], null])
  }
})

test('an error about no field of the panel is for the panel as a whole', () => {
  assert.equal(shown(), null)
  assert.equal(shown('id'), null)
  assert.equal(shown('message'), null)
  assert.equal(panelSlot(place([1, 1, 0], 'add', 0)), null)
  assert.equal(panelSlot(place([2], 'message')), null)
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

test('an error about a Thinking level is shown at that field of an Agent step', () => {
  const agent = readStepTree('steps:\n  - {id: a, type: agent}\n').tree!
  const placed = placeError(agent, 'Wrong.', { step: [0], field: ['thinking'] })
  assert.deepEqual(panelSlot(placed)?.path.slice(2), ['thinking'])
})

test('an error about a Model step is shown at the field of its panel', () => {
  const model = readStepTree('steps:\n  - {id: m, type: model}\n').tree!
  const slot = (...field: (string | number)[]) => {
    const placed = placeError(model, 'Wrong.', { step: [0], field })
    return panelSlot(placed)?.path.slice(2) ?? null
  }
  assert.deepEqual(slot('backend'), ['backend'])
  assert.deepEqual(slot('output'), ['output'])
  assert.deepEqual(slot('limits', 'minutes'), ['limits', 'minutes'])
  assert.deepEqual(slot('model'), ['model'])
  assert.deepEqual(slot('ask', 'questions'), ['ask', 'questions'])
  assert.deepEqual(slot('assess', 'kind'), ['assess', 'kind'])
  // A Model step has no skill, changes_files or Grants.
  assert.equal(slot('skill'), null)
})

test('an error about a Merge step is placed on its card, with no field of a panel', () => {
  const merging = readStepTree(`
steps:
  - {id: work, type: agent}
  - {id: land, type: merge}
  - {id: after, type: agent}
`).tree!
  const placed = placeError(merging, 'Only a Condition or a Notify may follow a Merge step.', {
    step: [2],
    field: [],
  })
  assert.equal(placed.step?.id, 'after')
  const onMerge = placeError(merging, 'Needs a Step that changes files.', {
    step: [1],
    field: ['type'],
  })
  assert.equal(onMerge.step?.id, 'land')
})

test("an error in a Combine step's resolve is shown at the setting it is about", () => {
  const combine = readStepTree('steps:\n  - {id: c, type: combine, resolve: {}}\n').tree!
  const slot = (...field: (string | number)[]) => {
    const found = panelSlot(placeError(combine, 'Wrong.', { step: [0], field }))
    return found && [found.path.slice(2), found.item]
  }
  assert.deepEqual(slot('resolve'), [['resolve'], null])
  assert.deepEqual(slot('resolve', 'grants', 1), [['resolve', 'grants'], 1])
  assert.deepEqual(slot('resolve', 'limits'), [['resolve', 'limits'], null])
  assert.deepEqual(slot('resolve', 'limits', 'usd'), [['resolve', 'limits', 'usd'], null])
  assert.deepEqual(slot('resolve', 'limits', 'tokens'), [['resolve', 'limits', 'tokens'], null])
  assert.deepEqual(slot('resolve', 'agent'), [['resolve', 'agent'], null])
  assert.deepEqual(slot('resolve', 'model'), [['resolve', 'model'], null])
})

test("an error in a Delegate step's resolve is shown at the setting it is about", () => {
  const tree = readStepTree(
    'steps:\n  - {id: d, type: delegate, tasks: t, workflow: w, approved_by: a, resolve: {}}\n',
  ).tree!
  const slot = (...field: (string | number)[]) => {
    const found = panelSlot(placeError(tree, 'Wrong.', { step: [0], field }))
    return found && [found.path.slice(2), found.item]
  }
  assert.deepEqual(slot('resolve'), [['resolve'], null])
  assert.deepEqual(slot('resolve', 'grants', 1), [['resolve', 'grants'], 1])
  assert.deepEqual(slot('resolve', 'limits', 'usd'), [['resolve', 'limits', 'usd'], null])
  assert.equal(slot('tasks'), null)
})

test('an error about pull_request is shown at its field, the body one level down', () => {
  const at = (...field: (string | number)[]) => panelSlot(place([0], ...field))
  assert.deepEqual(at('pull_request', 'body'), { path: ['steps', 0, 'pull_request', 'body'], item: null })
  assert.deepEqual(at('pull_request'), { path: ['steps', 0, 'pull_request'], item: null })
})

test("an error in a block of a Merge step is shown at the setting it is about", () => {
  const tree = readStepTree('steps:\n  - {id: m, type: merge, resolve: {}, fix_checks: {}}\n').tree!
  const slot = (...field: (string | number)[]) => {
    const found = panelSlot(placeError(tree, 'Wrong.', { step: [0], field }))
    return found && [found.path.slice(2), found.item]
  }
  for (const key of ['resolve', 'fix_checks']) {
    assert.deepEqual(slot(key), [[key], null])
    assert.deepEqual(slot(key, 'rounds'), [[key, 'rounds'], null])
    assert.deepEqual(slot(key, 'grants', 0), [[key, 'grants'], 0])
    assert.deepEqual(slot(key, 'limits', 'usd'), [[key, 'limits', 'usd'], null])
  }
  assert.deepEqual(slot('resolve', 'verify', 'commands', 0), [['resolve', 'verify'], 'commands'])
  assert.deepEqual(slot('resolve', 'verify', 'model'), [['resolve', 'verify', 'model'], null])
})
