import assert from 'node:assert/strict'
import { test } from 'node:test'
import { typed } from './fieldEdits.ts'
import {
  addVerifyCommand,
  readVerify,
  readVerifySettings,
  removeVerifyCommand,
  setVerifyDir,
  setVerifySetting,
  setVerifyRun,
} from './verifyStep.ts'
import { type Edit, editYaml, whyNotEditable } from './yamlEdit.ts'

const STEP = ['steps', 0]

const file = (step: string) => `version: 1
name: x
steps:
  - id: a
    type: agent
${step}`

const bare = file('    prompt: go\n')

const verified = file(`    verify:
      rounds: 2 # twice
      commands:
        # lint first
        - { run: ruff check ., dir: backend }
        - run: npm test # slow
    prompt: go
`)

const edited = (text: string, ...edits: Edit[]): string => {
  const result = editYaml(text, ...edits)
  assert.equal(result.reason, null)
  return result.text!
}

test('the commands of a Step are read, whatever the way they are written', () => {
  assert.deepEqual(readVerify(verified, STEP), [
    { run: 'ruff check .', dir: 'backend' },
    { run: 'npm test', dir: '' },
  ])
  assert.deepEqual(readVerify(bare, STEP), [])
})

test('a first command makes the block, and the next ones go in it', () => {
  const one = edited(bare, addVerifyCommand(bare, STEP))
  assert.deepEqual(readVerify(one, STEP), [{ run: '', dir: '' }])
  assert.ok(one.includes('    prompt: go'))
  const two = edited(one, addVerifyCommand(one, STEP))
  assert.equal(readVerify(two, STEP).length, 2)
})

test('a command is changed in place, the comments and the other keys staying', () => {
  const text = edited(verified, setVerifyRun(STEP, 1, 'npm run lint'))
  assert.equal(text, verified.replace('run: npm test', 'run: npm run lint'))
  assert.equal(
    edited(verified, setVerifyDir(STEP, 0, 'frontend')),
    verified.replace('dir: backend', 'dir: frontend'),
  )
  assert.equal(
    edited(verified, setVerifyDir(STEP, 1, 'web')),
    verified.replace('run: npm test # slow', 'run: npm test # slow\n          dir: web'),
  )
})

test('an emptied folder is taken out, and typing it again keeps its place', () => {
  const none = edited(verified, setVerifyDir(STEP, 0, ''))
  assert.deepEqual(readVerify(none, STEP)[0], { run: 'ruff check .', dir: '' })
  let held = null
  let text = verified
  for (const value of ['', 'b', 'backend']) {
    held = typed(held, text, setVerifyDir(STEP, 0, value))
    assert.equal(held.reason, null)
    text = held.made
  }
  assert.equal(text, verified)
})

test('a command is removed, the block going with its last', () => {
  const text = edited(verified, removeVerifyCommand(verified, STEP, 0))
  assert.deepEqual(readVerify(text, STEP), [{ run: 'npm test', dir: '' }])
  assert.ok(text.includes('rounds: 2 # twice'))
  const last = edited(text, removeVerifyCommand(text, STEP, 0))
  assert.deepEqual(readVerify(last, STEP), [])
  assert.ok(!last.includes('verify'))
  // The comments of what went stay in the file.
  for (const comment of ['# twice', '# lint first', '# slow']) assert.ok(last.includes(comment))
})

test('an anchor or alias has the edit refused, with a pointer to the YAML view', () => {
  const text = file(`    verify: &v
      commands:
        - run: make
    prompt: go
  - id: b
    type: agent
    verify: *v
`)
  for (const edit of [
    setVerifyRun(STEP, 0, 'x'),
    removeVerifyCommand(text, STEP, 0),
    addVerifyCommand(text, STEP),
    setVerifyRun(['steps', 1], 0, 'x'),
  ]) {
    const result = editYaml(text, edit)
    assert.equal(result.text, null)
    assert.match(result.reason!, /YAML view/)
  }
  assert.match(whyNotEditable(text, [...STEP, 'verify'])!, /YAML view/)
  assert.match(whyNotEditable(text, ['steps', 1, 'verify'])!, /YAML view/)
})

test('rounds, minutes and model are read, written and taken out, the rest staying', () => {
  assert.deepEqual(readVerifySettings(verified, STEP), { rounds: '2', minutes: '', model: '' })
  assert.equal(
    edited(verified, setVerifySetting(STEP, 'rounds', 3)),
    verified.replace('rounds: 2 # twice', 'rounds: 3 # twice'),
  )
  const timed = edited(verified, setVerifySetting(STEP, 'minutes', 15))
  assert.equal(readVerifySettings(timed, STEP).minutes, '15')
  const modelled = edited(verified, setVerifySetting(STEP, 'model', 'haiku'))
  assert.equal(readVerifySettings(modelled, STEP).model, 'haiku')
  assert.equal(readVerify(modelled, STEP).length, 2)
  const none = edited(modelled, setVerifySetting(STEP, 'model', null))
  assert.equal(none, verified)
  assert.deepEqual(readVerifySettings(bare, STEP), { rounds: '', minutes: '', model: '' })
})

test('a setting of an aliased block is refused, with a pointer to the YAML view', () => {
  const text = file(`    verify: &v
      commands:
        - run: make
    prompt: go
`)
  const result = editYaml(text, setVerifySetting(STEP, 'rounds', 3))
  assert.equal(result.text, null)
  assert.match(result.reason!, /YAML view/)
})
