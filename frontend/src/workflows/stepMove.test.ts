import assert from 'node:assert/strict'
import { readFileSync } from 'node:fs'
import { test } from 'node:test'
import { movePositions, moveStepTo, type MovePosition } from './stepMove.ts'
import { readStepTree, stepAt } from './stepTree.ts'

const triage = readFileSync(new URL('./fixtures/pipeline.yaml', import.meta.url), 'utf8')

const small = `steps:
  - id: a
    type: agent
  - id: c
    type: condition
    value: a.out
    cases:
      x: []
    otherwise: []
  - id: m
    type: agent
  - id: n
    type: notify
    message: "{{ m.out }}"
`
const reads = { reads: { c: ['a'], n: ['m'] } }

const at = (positions: MovePosition[], list: (string | number)[], index: number) => {
  const found = positions.find(
    (p) => p.list.length === list.length && p.list.every((k, i) => k === list[i]) && p.index === index,
  )
  assert.ok(found, `a place at ${list.join('.')}[${index}]`)
  return found
}

const ids = (text: string): string[] => {
  const walk = (steps: ReturnType<typeof readStepTree>['tree'] & object): string[] =>
    steps.steps.flatMap((s) => [s.id, ...(s.kind === 'condition' ? s.branches.flatMap(walk) : [])])
  return walk(readStepTree(text).tree!)
}

test('places are listed in every list and branch, empty ones too, but not where the Step stands', () => {
  const positions = movePositions(small, ['steps', 3])
  // The top: before a, c, m (not right before n, where n stands), and after n is where it stands.
  assert.deepEqual(
    positions.filter((p) => p.within === null).map((p) => p.index),
    [0, 1, 2],
  )
  const empty = at(positions, ['steps', 1, 'cases', 'x'], 0)
  assert.deepEqual(empty.within, { condition: 'c', branch: 'x', otherwise: false })
  assert.equal(empty.before, null)
  assert.equal(empty.after, null)
  const otherwise = at(positions, ['steps', 1, 'otherwise'], 0)
  assert.equal(otherwise.within?.otherwise, true)
})

test('a Condition is not offered its own branches', () => {
  const positions = movePositions(triage, ['steps', 1])
  // Only the top, before itself where it stands last: none of its own branches.
  assert.deepEqual(
    positions.map((p) => [p.list, p.index]),
    [[['steps'], 0]],
  )
})

test('a Step is offered the places of nested branches, with the Steps either side', () => {
  const positions = movePositions(triage, ['steps', 0])
  const place = at(positions, ['steps', 1, 'cases', 'needs_info'], 2)
  assert.equal(place.after, 'ask')
  assert.equal(place.before, 'tell-questions')
  assert.deepEqual(place.within, { condition: 'route', branch: 'needs_info', otherwise: false })
  at(positions, ['steps', 1, 'cases', 'ready_for_agent', 1, 'cases', 'no'], 0)
})

test('a safe move carries no warning, and an unchecked one neither', () => {
  const safe = movePositions(small, ['steps', 2], reads)
  assert.equal(at(safe, ['steps'], 1).warning, null)
  assert.ok(movePositions(small, ['steps', 2]).every((p) => p.warning === null))
})

test('a value made in a branch and read after the Condition is warned of', () => {
  const warned = at(movePositions(small, ['steps', 2], reads), ['steps', 1, 'cases', 'x'], 0)
  assert.equal(warned.warning, 'n reads m, which is made in a branch that may not run before it.')
})

test('a Step moved below one that reads it is warned of, naming both', () => {
  const warned = at(movePositions(small, ['steps', 0], reads), ['steps'], 3)
  assert.equal(warned.warning, 'c reads a, which would run after it.')
  // And a Step moved above what it reads.
  assert.equal(
    at(movePositions(small, ['steps', 3], reads), ['steps'], 0).warning,
    'n reads m, which would run after it.',
  )
})

test('a reference already broken is not blamed on the move', () => {
  const broken = { reads: { a: ['m'] } }
  assert.ok(movePositions(small, ['steps', 1], broken).every((p) => p.warning === null))
  // But a new one is, even beside it.
  const both = { reads: { a: ['m'], n: ['m'] } }
  assert.match(at(movePositions(small, ['steps', 3], both), ['steps'], 0).warning!, /^n reads m/)
})

test('a Step moved within its list is moved as Move up and down move it', () => {
  const moved = moveStepTo(small, ['steps', 0], ['steps'], 3)
  assert.equal(moved.reason, null)
  assert.deepEqual(ids(moved.text!), ['c', 'm', 'a', 'n'])
  assert.deepEqual(moved.open, ['steps', 2])
  const up = moveStepTo(small, ['steps', 3], ['steps'], 0)
  assert.deepEqual(ids(up.text!), ['n', 'a', 'c', 'm'])
  assert.deepEqual(up.open, ['steps', 0])
})

test('a Step moved into a branch is one change to the text', () => {
  const moved = moveStepTo(small, ['steps', 2], ['steps', 1, 'cases', 'x'], 0)
  assert.equal(moved.reason, null)
  assert.equal(
    moved.text,
    `steps:
  - id: a
    type: agent
  - id: c
    type: condition
    value: a.out
    cases:
      x:
        - id: m
          type: agent
    otherwise: []
  - id: n
    type: notify
    message: "{{ m.out }}"
`,
  )
  assert.deepEqual(moved.open, ['steps', 1, 'cases', 'x', 0])
})

test('a Step moved out of a branch to before the Condition keeps its place right', () => {
  const inside = moveStepTo(small, ['steps', 2], ['steps', 1, 'cases', 'x'], 0).text!
  const out = moveStepTo(inside, ['steps', 1, 'cases', 'x', 0], ['steps'], 0)
  assert.equal(out.reason, null)
  assert.deepEqual(ids(out.text!), ['m', 'a', 'c', 'n'])
  assert.deepEqual(out.open, ['steps', 0])
  const after = moveStepTo(inside, ['steps', 1, 'cases', 'x', 0], ['steps'], 2)
  assert.deepEqual(ids(after.text!), ['a', 'c', 'm', 'n'])
  assert.deepEqual(after.open, ['steps', 2])
})

test('a Step moved out of a Condition in the file keeps the Condition whole', () => {
  const moved = moveStepTo(triage, ['steps', 1, 'otherwise', 0], ['steps'], 0)
  assert.equal(moved.reason, null)
  const tree = readStepTree(moved.text!).tree!
  assert.equal(stepAt(tree, moved.open!)?.id, 'tell-other')
  assert.deepEqual(moved.open, ['steps', 0])
  assert.equal(ids(moved.text!).filter((id) => id === 'tell-other').length, 1)
  assert.equal(ids(moved.text!).length, ids(triage).length)
})

test('a place not offered is refused, and the text stays', () => {
  const own = moveStepTo(triage, ['steps', 1], ['steps', 1, 'otherwise'], 0)
  assert.equal(own.text, null)
  assert.equal(moveStepTo(small, ['steps', 1], ['steps'], 1).text, null)
})

test('a Step with a comment on it or above it is not moved between lists, but within one', () => {
  const above = small.replace('  - id: m\n', '  # makes the thing\n  - id: m\n')
  const refused = moveStepTo(above, ['steps', 2], ['steps', 1, 'cases', 'x'], 0)
  assert.equal(refused.text, null)
  assert.match(refused.reason!, /comment.*YAML view/)
  const inside = small.replace('    type: agent\n  - id: n', '    type: agent # inner\n  - id: n')
  assert.equal(moveStepTo(inside, ['steps', 2], ['steps', 1, 'cases', 'x'], 0).text, null)
  // Within a list the comment travels with it.
  const moved = moveStepTo(above, ['steps', 2], ['steps'], 0)
  assert.equal(moved.reason, null)
  assert.ok(moved.text!.startsWith('steps:\n  # makes the thing\n  - id: m\n'))
})

test('a Step written on one line is not moved between lists', () => {
  const flow = small.replace('  - id: m\n    type: agent\n', '  - { id: m, type: agent }\n')
  const refused = moveStepTo(flow, ['steps', 2], ['steps', 1, 'cases', 'x'], 0)
  assert.equal(refused.text, null)
  assert.match(refused.reason!, /YAML view/)
})

test('a comment elsewhere in the file stays where it was in a move between lists', () => {
  const text = small.replace('  - id: a\n', '  # first\n  - id: a\n')
  const moved = moveStepTo(text, ['steps', 2], ['steps', 1, 'cases', 'x'], 0)
  assert.equal(moved.reason, null)
  assert.ok(moved.text!.includes('  # first\n  - id: a\n'))
})
