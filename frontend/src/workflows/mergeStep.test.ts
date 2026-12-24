import assert from 'node:assert/strict'
import { test } from 'node:test'
import { chooseGrant, setLimit } from './agentStep.ts'
import { setText } from './fieldEdits.ts'
import {
  fixChecksPath,
  readFixChecks,
  readMergeResolve,
  ROUNDS,
  setFixChecks,
  setFixChecksAgent,
  setRounds,
} from './mergeStep.ts'
import { resolvePath, setResolve, setResolveAgent } from './combineStep.ts'
import { addVerifyCommand, readVerify, removeVerifyCommand } from './verifyStep.ts'
import { type Edit, editYaml } from './yamlEdit.ts'

const MERGE = ['steps', 1]
const FIX = fixChecksPath(MERGE)

const edited = (text: string, ...edits: Edit[]): string => {
  const result = editYaml(text, ...edits)
  assert.equal(result.reason, null)
  return result.text!
}

/** A file whose Merge step ends in this, between comments and a Step that must stay as written. */
const merging = (fix: string) => `# Mine.
grants:
  net: { domains: [a.example] }   # the registry
steps:
  - { id: a, type: agent, prompt: 'Do it' }
  # Merges.
  - id: m
    type: merge   # now
${fix}  - { id: n, type: notify, message: 'Done' }
`

test('fix_checks: is turned on as {} and off again, keeping the rest of the file', () => {
  const on = edited(merging(''), setFixChecks(MERGE, true))
  assert.equal(on, merging('    fix_checks: {}\n'))
  assert.equal(edited(on, setFixChecks(MERGE, false)), merging(''))
  const set = merging('    fix_checks:\n      rounds: 3\n      model: opus\n')
  assert.equal(edited(set, setFixChecks(MERGE, false)), merging(''))
})

test('an empty fix_checks: is neither on nor off, and turning it on writes {}', () => {
  const bare = merging('    fix_checks:\n')
  assert.equal(readFixChecks(bare, MERGE), null)
  assert.equal(edited(bare, setFixChecks(MERGE, true)), merging('    fix_checks: {}\n'))
})

test('rounds offers 1 to 3, writes any but the default, and leaves {} for the default', () => {
  assert.deepEqual(ROUNDS, [1, 2, 3])
  const none = merging('    fix_checks: {}\n')
  assert.equal(readFixChecks(none, MERGE)!.rounds, 2)
  const three = edited(none, setRounds(MERGE, 3))
  assert.equal(three, merging('    fix_checks: { rounds: 3 }\n'))
  assert.equal(readFixChecks(three, MERGE)!.rounds, 3)
  assert.equal(edited(three, setRounds(MERGE, 2)), none)
  assert.equal(edited(none, setRounds(MERGE, 1)), merging('    fix_checks: { rounds: 1 }\n'))
})

test('each other setting of fix_checks: is written, and {} is left once none is set', () => {
  const none = merging('    fix_checks: {}\n')
  const settings: [Edit[], string, (text: string) => Edit[]][] = [
    [
      chooseGrant(none, FIX, 'net', true),
      '{ grants: [net] }',
      (text) => chooseGrant(text, FIX, 'net', false),
    ],
    [
      [setLimit(none, FIX, 'minutes', 10)],
      '{ limits: { minutes: 10 } }',
      (text) => [setLimit(text, FIX, 'minutes', null)],
    ],
    [[setFixChecksAgent(MERGE, 'codex')], '{ agent: codex }', () => [setFixChecksAgent(MERGE, '')]],
    [
      [setText([...FIX, 'model'], 'opus', true)],
      '{ model: opus }',
      () => [setText([...FIX, 'model'], '', true)],
    ],
  ]
  for (const [edits, written, undo] of settings) {
    const text = edited(none, ...edits)
    assert.equal(text, merging(`    fix_checks: ${written}\n`))
    assert.equal(edited(text, ...undo(text)), none)
  }
})

test('a loaded fix_checks: shows its values', () => {
  assert.equal(readFixChecks(merging(''), MERGE), null)
  const found = readFixChecks(
    merging(
      '    fix_checks: { rounds: 3, agent: codex, grants: [net], limits: { tokens: 5 }, model: gpt }\n',
    ),
    MERGE,
  )!
  assert.deepEqual(
    [found.rounds, found.agent, found.grants, found.model],
    [3, 'codex', ['net'], 'gpt'],
  )
  assert.deepEqual(found.limits, [
    { limit: 'minutes', value: null },
    { limit: 'tokens', value: '5' },
  ])
  // Only the Merge step's own `fix_checks:` is read, not a Combine step's `resolve:`.
  assert.equal(readFixChecks(merging('    resolve: {}\n'), MERGE), null)
})

test('resolve: is turned on as {} and off again, apart from fix_checks:', () => {
  const none = merging('    fix_checks: {}\n')
  const on = edited(none, setResolve(MERGE, true))
  assert.equal(on, merging('    fix_checks: {}\n    resolve: {}\n'))
  assert.equal(readMergeResolve(on, MERGE)!.rounds, 2)
  assert.equal(edited(on, setResolve(MERGE, false)), none)
  assert.equal(readMergeResolve(none, MERGE), null)
  assert.equal(readMergeResolve(merging('    resolve:\n'), MERGE), null)
})

test("resolve:'s rounds are its own, and the default leaves {}", () => {
  const none = merging('    resolve: {}\n')
  const three = edited(none, setRounds(MERGE, 3, 'resolve'))
  assert.equal(three, merging('    resolve: { rounds: 3 }\n'))
  assert.equal(readMergeResolve(three, MERGE)!.rounds, 3)
  assert.equal(edited(three, setRounds(MERGE, 2, 'resolve')), none)
  const agent = edited(none, setResolveAgent(MERGE, 'codex'))
  assert.equal(readMergeResolve(agent, MERGE)!.agent, 'codex')
})

test('a Verify command is written into resolve:, and taking the last out leaves it on', () => {
  for (const none of [merging('    resolve: {}\n'), merging('    resolve:\n      rounds: 3\n')]) {
    const at = resolvePath(MERGE)
    const one = edited(none, addVerifyCommand(none, at))
    assert.deepEqual(readVerify(one, at), [{ run: '', dir: '' }])
    const out = edited(one, removeVerifyCommand(one, at, 0))
    assert.equal(out, none)
  }
  // With nothing else in it, a block in block style stays written as {}.
  const only = merging('    resolve:\n      verify:\n        commands:\n          - run: make\n')
  const out = edited(only, removeVerifyCommand(only, resolvePath(MERGE), 0))
  assert.notEqual(readMergeResolve(out, MERGE), null)
})
