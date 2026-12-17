import assert from 'node:assert/strict'
import { readFileSync } from 'node:fs'
import { test } from 'node:test'
import { addStep, deleteStep, deletionWarning, moveStep, type Reshaped } from './stepOps.ts'
import { readStepTree, stepAt, type StepList } from './stepTree.ts'

const triage = readFileSync(
  new URL('./fixtures/pipeline.yaml', import.meta.url),
  'utf8',
)

const done = (result: Reshaped) => {
  assert.equal(result.reason, null)
  return result as Extract<Reshaped, { reason: null }>
}

/** The reference file with one stretch of it, found once, written otherwise. */
const triageWith = (written: string, instead: string): string => {
  assert.equal(triage.split(written).length, 2, `once in the file: ${written}`)
  return triage.replace(written, () => instead)
}

// Paths into the reference Workflow.
const ROUTE = ['steps', 1]
const NEEDS_INFO = [...ROUTE, 'cases', 'needs_info']
const READY = [...ROUTE, 'cases', 'ready_for_agent']
const NO = [...READY, 1, 'cases', 'no']

test('a Step is added at the end of a list, with an id of its own and empty fields', () => {
  const added = done(addStep(triage, [...ROUTE, 'otherwise'], 1, 'notify'))
  assert.equal(
    added.text,
    `${triage}      - id: notify-1\n        type: notify\n        message: ""\n`,
  )
  assert.deepEqual(added.open, [...ROUTE, 'otherwise', 1])
})

test('a Step of each kind is added before another, in a nested branch', () => {
  const before = '        - id: tell-questions\n'
  const written = {
    agent: '',
    model: '',
    condition: '          value: ""\n          cases: {}\n          otherwise: []\n',
    issue: '          comment: ""\n',
    notify: '          message: ""\n',
    gate: '          message: ""\n          answers: []\n',
    merge: '',
  } as const
  for (const [kind, fields] of Object.entries(written)) {
    const added = done(addStep(triage, NEEDS_INFO, 2, kind as keyof typeof written))
    assert.equal(
      added.text,
      triageWith(before, `        - id: ${kind}-1\n          type: ${kind}\n${fields}${before}`),
    )
  }
})

test('an empty branch becomes a block of Steps when one is added', () => {
  assert.equal(
    done(addStep(triage, NO, 0, 'gate')).text,
    triageWith(
      '            no: []\n',
      '            no:\n              - id: gate-1\n                type: gate\n' +
        '                message: ""\n                answers: []\n',
    ),
  )
  assert.equal(
    done(addStep('steps: [] # none yet\n', ['steps'], 0, 'issue')).text,
    'steps: # none yet\n  - id: issue-1\n    type: issue\n    comment: ""\n',
  )
})

test('a branch emptied of its last Step takes one again', () => {
  const emptied = done(deleteStep(triage, [...ROUTE, 'cases', 'wontfix', 0])).text
  const filled = done(addStep(emptied, [...ROUTE, 'cases', 'wontfix'], 0, 'notify')).text
  assert.equal(
    filled,
    triageWith(
      '        - id: tell-wontfix\n          type: notify\n' +
        '          message: "{{ task.title }}: triage says wontfix, your call"\n',
      '        - id: notify-1\n          type: notify\n          message: ""\n',
    ),
  )
})

test('a new id is one no Step has, wherever it is', () => {
  const once = done(addStep(triage, NO, 0, 'notify')).text
  assert.ok(done(addStep(once, ['steps'], 0, 'notify')).text.includes('- id: notify-2\n'))
})

/** The reference file from the first of `from` up to the first of `to` after it. */
const stretch = (from: string, to: string) => {
  const start = triage.indexOf(from)
  assert.ok(start >= 0, from)
  return triage.slice(start, triage.indexOf(to, start))
}

test('a Step is moved up with the comment above it, all else as it was', () => {
  const approve = stretch('        - id: approve\n', '        # "no" writes')
  const decide = stretch('        # "no" writes', '\n      ready_for_human:')
  const moved = done(moveStep(triage, [...READY, 1], -1))
  assert.equal(moved.text, triageWith(approve + decide, `${decide}${approve}`))
  assert.deepEqual(moved.open, [...READY, 0])
  // And back again.
  assert.equal(done(moveStep(moved.text, [...READY, 0], 1)).text, triage)
})

test('the blank line between two Steps stays between them', () => {
  const first = stretch('  - id: triage\n', '\n  - id: route\n')
  const second = triage.slice(triage.indexOf('  - id: route\n'))
  const moved = done(moveStep(triage, ['steps', 0], 1))
  assert.equal(moved.text, triageWith(`${first}\n${second}`, `${second}\n${first}`))
  assert.deepEqual(moved.open, ['steps', 1])
  assert.equal(done(moveStep(moved.text, ['steps', 1], -1)).text, triage)
})

test('a Step is moved within a nested branch, flow Steps too', () => {
  const ask = stretch('        - id: ask\n', '        - id: tell-questions\n')
  const tell = stretch('        - id: tell-questions\n', '\n      ready_for_agent:')
  assert.equal(
    done(moveStep(triage, [...NEEDS_INFO, 2], -1)).text,
    triageWith(ask + tell, tell + ask),
  )
  assert.equal(
    done(moveStep('steps: [{ id: a, type: gate }, { id: b, type: gate }]\n', ['steps', 0], 1)).text,
    'steps: [{ id: b, type: gate }, { id: a, type: gate }]\n',
  )
})

test('comments of a Step go with it: those above it and those indented under it', () => {
  const text = `s:
  # about a
  - id: a # a
    # more about a

  # about neither

  # about b
  - id: b
    x: |
      # text
m: 1
`
  assert.equal(
    done(moveStep(text, ['s', 1], -1)).text,
    `s:
  # about b
  - id: b
    x: |
      # text

  # about neither

  # about a
  - id: a # a
    # more about a
m: 1
`,
  )
})

test('a Step at the end of its list stays where it is', () => {
  assert.equal(done(moveStep(triage, ['steps', 0], -1)).text, triage)
  const last = done(moveStep(triage, ['steps', 1], 1))
  assert.equal(last.text, triage)
  assert.deepEqual(last.open, ['steps', 1])
})

test('Steps an anchor or alias has a part in are moved or deleted in the YAML view', () => {
  const text = 's:\n  - &a\n    id: a\n  - id: b\n  - id: c\nt: *a\n'
  for (const result of [
    moveStep(text, ['s', 0], 1),
    moveStep(text, ['s', 1], -1),
    deleteStep(text, ['s', 0]),
  ]) {
    assert.equal(result.text, null)
    assert.match(result.reason!, /anchor.*YAML view/)
  }
  assert.equal(
    done(moveStep(text, ['s', 1], 1)).text,
    's:\n  - &a\n    id: a\n  - id: c\n  - id: b\nt: *a\n',
  )
})

test('a Step is deleted, its branches with it and its comments kept', () => {
  const tell = stretch('        - id: tell-questions\n', '\n      ready_for_agent:')
  const deleted = done(deleteStep(triage, [...NEEDS_INFO, 2]))
  assert.equal(deleted.text, triageWith(tell, ''))
  assert.equal(deleted.open, null)
  const route = done(deleteStep(triage, ROUTE)).text
  assert.equal(route.indexOf('- id: route'), -1)
  assert.equal(route.indexOf('- id: approve'), -1)
  assert.ok(route.startsWith(triage.slice(0, triage.indexOf('  - id: route'))))
  assert.ok(route.includes('# "no" writes nothing to GitHub and the Run is Completed.'))
})

test('you are told of the branches that go with a Step you delete', () => {
  const tree = readStepTree(triage).tree!
  assert.equal(deletionWarning(stepAt(tree, ['steps', 0])!), null)
  assert.equal(
    deletionWarning(stepAt(tree, ROUTE)!),
    'Delete route? Its branches go with it, and the 17 Steps in them.',
  )
  const added = done(addStep(triage, NO, 0, 'condition')).text
  assert.equal(deletionWarning(stepAt(readStepTree(added).tree!, [...NO, 0])!), null)
  const one = 'steps:\n- id: c\n  type: condition\n  cases:\n    x: []\n'
  assert.equal(
    deletionWarning(readStepTree(one).tree!.steps[0]),
    'Delete c? Its branches go with it.',
  )
})

test('every Step of the reference Workflow can be moved and deleted, comments kept', () => {
  const comments = triage.match(/(?<=^ *)#(?!#).*$/gm)!
  const places = (list: StepList): (string | number | boolean | null)[][] =>
    list.steps.flatMap((step) => [
      step.path,
      ...(step.kind === 'condition' ? step.branches.flatMap(places) : []),
    ])
  const all = places(readStepTree(triage).tree!)
  assert.equal(all.length, 19)
  for (const path of all) {
    const results = [deleteStep(triage, path)]
    for (const by of [-1, 1] as const) {
      const moved = done(moveStep(triage, path, by))
      results.push(moved)
      // At an end of its list.
      if (moved.text === triage) continue
      // Moved back, the file is as it was.
      assert.equal(done(moveStep(moved.text, moved.open!, by === 1 ? -1 : 1)).text, triage)
    }
    for (const result of results) {
      const { text } = done(result)
      for (const comment of comments) assert.ok(text.includes(comment), `${comment}: ${path}`)
    }
  }
})

test('a Step is added after, or above one that follows, a block that ends in a `#` line', () => {
  const file = `version: 1
projects: [a]
steps:
  - id: a
    type: agent
    prompt: |
      Do it.
      # Output
  - id: b
    type: notify
    message: hi
`
  assert.equal(
    addStep(file, ['steps'], 1, 'notify').text,
    file.replace('  - id: b\n', '  - id: notify-1\n    type: notify\n    message: ""\n  - id: b\n'),
  )
  // A comment about the Step below, at its indentation, stays with it.
  const commented = file.replace('  - id: b\n', '  # About b.\n  - id: b\n')
  assert.equal(
    addStep(commented, ['steps'], 1, 'notify').text,
    commented.replace(
      '  # About b.\n',
      '  - id: notify-1\n    type: notify\n    message: ""\n  # About b.\n',
    ),
  )
})

test('moving and deleting around a Merge step leaves its text as it was', () => {
  const text = `name: m\nsteps:\n  - { id: a, type: agent }\n  - { id: land, type: merge }\n  - { id: tell, type: notify, message: Hi }\n`
  const moved = done(moveStep(text, ['steps', 2], -1))
  assert.match(moved.text, /\{ id: land, type: merge \}/)
  assert.ok(moved.text.indexOf('id: tell') < moved.text.indexOf('id: land'))
  const deleted = done(deleteStep(text, ['steps', 0]))
  assert.match(deleted.text, /\{ id: land, type: merge \}/)
})

test('a Merge step is added with an id and no fields, after the Step that changes files', () => {
  const text = `name: m\nsteps:\n  - { id: build, type: agent }\n  - { id: tell, type: notify, message: Hi }\n`
  const added = done(addStep(text, ['steps'], 1, 'merge'))
  assert.match(added.text!, /- id: merge-1\n {4}type: merge\n/)
  assert.deepEqual(added.open, ['steps', 1])
  const tree = readStepTree(added.text!).tree!
  assert.deepEqual(
    tree.steps.map((step) => [step.id, step.kind]),
    [['build', 'agent'], ['merge-1', 'merge'], ['tell', 'notify']],
  )
})
