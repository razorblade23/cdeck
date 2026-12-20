import assert from 'node:assert/strict'
import { readFileSync } from 'node:fs'
import { test } from 'node:test'
import { addStep, deleteStep, deletionWarning, insertPattern, moveStep, type Reshaped } from './stepOps.ts'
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

// A Pattern as the backend serves it.
const PATTERNS = {
  ask: {
    steps: [
      { id: 'ask', type: 'gate' },
      { id: 'by_answer', type: 'condition', value: 'ask.answer' },
    ],
    wired: [{ step: 'by_answer', field: 'value', to: 'ask', suffix: '.answer' }],
    empty: [
      { step: 'ask', field: 'message' },
      { step: 'ask', field: 'answers' },
      { step: 'by_answer', field: 'cases' },
      { step: 'by_answer', field: 'otherwise' },
    ],
  },
  review: {
    steps: [
      { id: 'work', type: 'agent' },
      { id: 'review', type: 'gate' },
    ],
    wired: [],
    empty: [
      { step: 'work', field: 'prompt' },
      { step: 'review', field: 'message' },
      { step: 'review', field: 'answers' },
    ],
  },
  split: {
    steps: [
      { id: 'create_tasks', type: 'task', create: {} },
      { id: 'fan_out', type: 'delegate' },
      { id: 'wait', type: 'join', delegate: 'fan_out' },
      { id: 'combine_all', type: 'combine', join: 'wait' },
    ],
    wired: [
      { step: 'wait', field: 'delegate', to: 'fan_out' },
      { step: 'combine_all', field: 'join', to: 'wait' },
    ],
    empty: [
      { step: 'create_tasks', field: 'create.from' },
      { step: 'fan_out', field: 'tasks' },
      { step: 'fan_out', field: 'workflow' },
      { step: 'fan_out', field: 'approved_by' },
    ],
  },
  merge: {
    steps: [
      {
        id: 'if_clean',
        type: 'condition',
        cases: { clean: [{ id: 'merge_it', type: 'merge' }] },
        otherwise: [],
      },
    ],
    wired: [],
    empty: [{ step: 'if_clean', field: 'value' }],
  },
}

const stepsOfFile = (text: string) => {
  const tree = readStepTree(text).tree as StepList
  const ids: string[] = []
  const walk = (list: StepList) =>
    list.steps.forEach((step) => {
      ids.push(step.id)
      if (step.kind === 'condition') step.branches.forEach(walk)
    })
  walk(tree)
  return ids
}

const FILE = 'name: demo\n# keep me\nsteps:\n  - id: first\n    type: agent # and me\n    prompt: hi\n'

test('Ask me first is inserted with its Condition reading the Gate`s Answer and the rest empty', () => {
  const added = done(insertPattern(FILE, ['steps'], 1, PATTERNS.ask))
  assert.equal(
    added.text,
    `${FILE}  - id: ask\n    type: gate\n    message: ""\n    answers: []\n` +
      '  - id: by_answer\n    type: condition\n    value: ask.answer\n    cases: {}\n    otherwise: []\n',
  )
  assert.deepEqual(added.open, ['steps', 1])
})

test('Agent then my review is inserted with its fields empty', () => {
  const added = done(insertPattern(FILE, ['steps'], 0, PATTERNS.review))
  assert.deepEqual(stepsOfFile(added.text), ['work', 'review', 'first'])
  assert.match(added.text, /id: work\n {4}type: agent\n {4}prompt: ""\n/)
  assert.match(added.text, /id: review\n {4}type: gate\n {4}message: ""\n {4}answers: \[\]\n/)
})

test('Split into Child Tasks is inserted with Join and Combine wired and the rest empty', () => {
  const added = done(insertPattern(FILE, ['steps'], 1, PATTERNS.split))
  assert.deepEqual(stepsOfFile(added.text), ['first', 'create_tasks', 'fan_out', 'wait', 'combine_all'])
  assert.match(added.text, /id: create_tasks\n {4}type: task\n {4}create:\n {6}from: ""\n/)
  assert.match(added.text, /id: fan_out\n {4}type: delegate\n {4}tasks: ""\n {4}workflow: ""\n {4}approved_by: ""\n/)
  assert.match(added.text, /type: join\n {4}delegate: fan_out\n/)
  assert.match(added.text, /type: combine\n {4}join: wait\n/)
})

test('Merge when clean is inserted with its Merge in the clean case and the value empty', () => {
  const added = done(insertPattern(FILE, ['steps'], 1, PATTERNS.merge))
  assert.deepEqual(stepsOfFile(added.text), ['first', 'if_clean', 'merge_it'])
  assert.match(added.text, /value: ""/)
  assert.match(added.text, /clean:\n {8}- id: merge_it\n {10}type: merge\n/)
})

test('ids that clash with the file get new ones and the wired fields follow them', () => {
  const once = done(insertPattern(FILE, ['steps'], 1, PATTERNS.split)).text
  const twice = done(insertPattern(once, ['steps'], 5, PATTERNS.split))
  const ids = stepsOfFile(twice.text)
  assert.equal(new Set(ids).size, ids.length)
  assert.deepEqual(ids.slice(5), ['create_tasks_2', 'fan_out_2', 'wait_2', 'combine_all_2'])
  assert.match(twice.text, /id: wait_2\n {4}type: join\n {4}delegate: fan_out_2\n/)
  assert.match(twice.text, /id: combine_all_2\n {4}type: combine\n {4}join: wait_2\n/)
  const gate = done(insertPattern(twice.text, ['steps'], 0, PATTERNS.ask))
  const again = done(insertPattern(gate.text, ['steps'], 0, PATTERNS.ask))
  assert.match(again.text, /id: by_answer_2\n {4}type: condition\n {4}value: ask_2.answer\n/)
})

test('a nested Step id that clashes is made new too', () => {
  const once = done(insertPattern(FILE, ['steps'], 1, PATTERNS.merge)).text
  const twice = done(insertPattern(once, ['steps'], 0, PATTERNS.merge))
  assert.deepEqual(stepsOfFile(twice.text), ['if_clean_2', 'merge_it_2', 'first', 'if_clean', 'merge_it'])
})

test('comments of the file are kept', () => {
  const added = done(insertPattern(FILE, ['steps'], 0, PATTERNS.review)).text
  assert.match(added, /# keep me\n/)
  assert.match(added, /type: agent # and me\n/)
})

test('a Pattern goes into a branch', () => {
  const at = [...ROUTE, 'otherwise']
  const added = done(insertPattern(triage, at, 1, PATTERNS.review))
  assert.deepEqual(added.open, [...at, 1])
  assert.ok(stepsOfFile(added.text).includes('review'))
})

test('a file that is not readable is left as it is, with the reason', () => {
  const result = insertPattern('steps: [', ['steps'], 0, PATTERNS.review)
  assert.equal(result.text, null)
  assert.ok(result.reason)
})
