import assert from 'node:assert/strict'
import { readFileSync } from 'node:fs'
import { test } from 'node:test'
import { addItem, removeItem, setText, typed } from './fieldEdits.ts'
import { readStepTree, stepAt } from './stepTree.ts'
import { editYaml } from './yamlEdit.ts'

const triage = readFileSync(
  new URL('../../../docs/workflows/triage.yaml', import.meta.url),
  'utf8',
)

const NEEDS_INFO = ['steps', 1, 'cases', 'needs_info']
const ASK = [...NEEDS_INFO, 1]
const APPROVE = ['steps', 1, 'cases', 'ready_for_agent', 0]

test('a Step is found again by where it stands', () => {
  const tree = readStepTree(triage).tree!
  assert.equal(stepAt(tree, ASK)?.id, 'ask')
  assert.equal(stepAt(tree, APPROVE)?.id, 'approve')
  assert.equal(stepAt(tree, ['steps', 1, 'otherwise', 0])?.id, 'tell-other')
  assert.equal(stepAt(tree, ['steps', 7]), null)
})

test('emptying an optional field takes it out, and a required one is left empty', () => {
  assert.deepEqual(setText(['a'], 'x', true), { op: 'set', path: ['a'], value: 'x' })
  assert.deepEqual(setText(['a'], '', true), { op: 'remove', path: ['a'] })
  assert.deepEqual(setText(['a'], '', false), { op: 'set', path: ['a'], value: '' })
})

test('an item is added to a list and taken from it, an optional list going with its last', () => {
  assert.deepEqual(addItem(['l']), { op: 'insert', path: ['l'], value: '' })
  assert.deepEqual(removeItem(['l'], 0, 2, true), { op: 'remove', path: ['l', 0] })
  assert.deepEqual(removeItem(['l'], 0, 1, true), { op: 'remove', path: ['l'] })
  assert.deepEqual(removeItem(['l'], 0, 1, false), { op: 'remove', path: ['l', 0] })
})

test('typing a field character by character leaves it as typing it at once would', () => {
  const path = [...ASK, 'comment']
  let held = null
  let text = triage
  // Emptied, which takes the key out, and typed again.
  for (const value of ['{', '', 'S', 'Se', 'Seen']) {
    held = typed(held, text, setText(path, value, true))
    assert.equal(held.reason, null)
    text = held.made
  }
  assert.equal(text, triage.replace('comment: "{{ triage.comment }}"\n          remove', () => 'comment: "Seen"\n          remove'))
  // Back to what it was: nothing is changed.
  held = typed(held, text, setText(path, '{{ triage.comment }}', true))
  assert.equal(held.made, triage)
})

test('typing begins afresh once the text is changed some other way', () => {
  const message = [...APPROVE, 'message']
  const first = typed(null, triage, setText(message, 'Go?', false))
  const other = editYaml(first.made, { op: 'insert', path: [...APPROVE, 'answers'], value: 'x' }).text!
  const second = typed(first, other, setText(message, 'Go??', false))
  assert.ok(second.made.includes('answers: [go, no, x]'))
  assert.ok(second.made.includes('message: "Go??"'))
})

test('typing that is refused leaves the text and says why', () => {
  const text = 'a: &x 1\nb: *x\n'
  const held = typed(null, text, setText(['a'], '2', false))
  assert.equal(held.made, text)
  assert.match(held.reason!, /anchor/)
})
