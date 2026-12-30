import assert from 'node:assert/strict'
import { readFileSync } from 'node:fs'
import { test } from 'node:test'
import { parse } from 'yaml'
import {
  addItem,
  removeItem,
  setText,
  typed,
  typedName,
  type Naming,
  type Typing,
} from './fieldEdits.ts'
import { nameOutputField } from './agentStep.ts'
import { grantNameProblem, renameGrant } from './settings.ts'
import { renameStepId } from './stepRename.ts'
import { NAMING } from './testSchema.test.ts'
import { readStepTree, stepAt } from './stepTree.ts'
import { type Edit, editYaml, type Path } from './yamlEdit.ts'

const triage = readFileSync(
  new URL('./fixtures/pipeline.yaml', import.meta.url),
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

/** What typing `ins` at the end of the text at `path` leaves, checked at every keystroke. */
function typedAtEnd(source: string, path: Path, ins: string) {
  const valueIn = (text: string) =>
    path.reduce<unknown>((node, key) => (node as Record<string, unknown>)[String(key)], parse(text))
  let value = String(valueIn(source)).replace(/\n$/, '')
  let held: Typing | null = null
  let text = source
  for (const character of ins) {
    value += character
    held = typed(held, text, setText(path, value, false))
    assert.equal(held.reason, null, `at ${JSON.stringify(value.slice(-12))}`)
    text = held.made
    assert.equal(valueIn(text), value)
  }
  return text
}

test('paragraphs can be typed into a block that a blank line follows, which stays', () => {
  // In a folded block each newline is an empty line.
  for (const [style, gap] of [
    ['|', '\n\n'],
    ['>', '\n\n\n'],
  ]) {
    assert.equal(
      typedAtEnd(`a:\n  - m: ${style}\n      one\n\n  - m: x\n`, ['a', 0, 'm'], '\n\ntwo'),
      `a:\n  - m: ${style}-\n      one${gap}      two\n\n  - m: x\n`,
    )
  }
  // A quoted text, which becomes a block at its first newline.
  assert.equal(
    typedAtEnd('a:\n  - m: "one"\n\n  - m: x\n', ['a', 0, 'm'], '\n\ntwo'),
    'a:\n  - m: |-\n      one\n\n      two\n\n  - m: x\n',
  )
})

test('a paragraph break at the end of a block is written once, whatever follows it', () => {
  for (const [after, left] of [
    ['\n  - m: x\n', '\n  - m: x\n'],
    ['\n\n  - m: x\n', '\n  - m: x\n'],
    ['  - m: x\n', '\n  - m: x\n'],
    ['\n', '\n'],
    ['', '\n'],
  ]) {
    const source = `a:\n  - m: |\n      one\n${after}`
    const held = typed(null, source, setText(['a', 0, 'm'], 'one\n\n', false))
    assert.equal(held.reason, null, JSON.stringify(after))
    assert.equal(held.made, `a:\n  - m: |+\n      one\n${left}`)
  }
})

test('every text of the reference file takes a new paragraph', () => {
  const found: Path[] = []
  const walk = (value: unknown, path: Path) => {
    if (typeof value === 'object' && value !== null) {
      for (const [key, item] of Object.entries(value)) {
        walk(item, [...path, Array.isArray(value) ? Number(key) : key])
      }
    } else if (['prompt', 'message', 'comment'].includes(String(path.at(-1)))) found.push(path)
  }
  walk(parse(triage), [])
  assert.ok(found.length > 5)
  for (const path of found) typedAtEnd(triage, path, '\n\nNew paragraph.\n\nAnother.')
})

/** Type a name one value of the field after another, starting from the name the file has. */
function named(
  source: string,
  from: string,
  values: string[],
  rename: (before: string, from: string, to: string) => Edit[] | string,
) {
  let held: Naming | null = null
  let text = source
  let name = from
  const after: string[] = []
  for (const value of values) {
    held = typedName(held, text, name, value, rename)
    text = held.made
    name = held.name
    after.push(name)
  }
  return { text, after, reason: held!.reason }
}

test('a Grant is renamed in the text as its name is typed, in its place', () => {
  const source = 'grants:\n  web: {} # why\n  db: {}\n'
  const rename = (_: string, from: string, to: string) =>
    grantNameProblem(to, ['db']) ?? [renameGrant(from, to)]

  const half = named(source, 'web', ['we', 'w', '', 'n', 'ne'], rename)
  assert.equal(half.text, 'grants:\n  ne: {} # why\n  db: {}\n')
  assert.deepEqual(half.after, ['we', 'w', 'web', 'n', 'ne'])
  // Typed back to what it was, the file is as it was.
  assert.equal(named(source, 'web', ['we', 'web'], rename).text, source)
  // A name that can't be written leaves the file with the one it had, and says why.
  const taken = named(source, 'web', ['d', 'db'], rename)
  assert.equal(taken.text, source)
  assert.match(taken.reason!, /already a Grant `db`/)
  assert.equal(named(source, 'web', ['d', 'db', 'db2'], rename).text, source.replace('web:', 'db2:'))
})

test('an output field half typed as the name of another takes nothing from it', () => {
  const source = `steps:
  - id: a
    type: agent
    output:
      type: object
      required: [first, x]
      properties:
        first: {type: string}
        x: {type: string}
`
  const rename = (before: string, from: string, to: string) =>
    nameOutputField(before, ['steps', 0], from, to)

  const made = named(source, 'first', ['', 'x', 'xy'], rename)

  assert.deepEqual(made.after, ['first', 'first', 'xy'])
  assert.equal(
    made.text,
    source.replace('[first, x]', '[xy, x]').replace('first: {', 'xy: {'),
  )
})

test('a Step is renamed in the text as its id is typed, and what names it follows', () => {
  const source = `steps:
  - id: a
    type: agent
    prompt: Do it
  - id: b
    type: notify
    message: "{{ a.result }} done"
`
  const rename = (text: string, from: string, to: string) => renameStepId(text, from, to, NAMING)
  const half = named(source, 'a', ['', 'x', 'xy'], rename)
  assert.deepEqual(half.after, ['a', 'x', 'xy'])
  assert.equal(half.text, source.replace('id: a', 'id: xy').replace('{{ a.', '{{ xy.'))
  // Typed back to what it was, the file is as it was.
  assert.equal(named(source, 'a', ['x', 'a'], rename).text, source)
  // A refusal is shown at the field and the file keeps the id it had.
  const taken = named(source, 'a', ['b'], rename)
  assert.equal(taken.text, source)
  assert.match(taken.reason!, /already has the id b/)
  const bad = named(source, 'a', ['1'], rename)
  assert.equal(bad.text, source)
  assert.match(bad.reason!, /begins with a letter/)
})

test('an id named inside an anchor is refused with a pointer to the YAML view', () => {
  const source = `steps:
  - id: a
    type: agent
    prompt: &p "{{ a.x }}"
  - id: b
    type: agent
    prompt: *p
`
  const made = named(source, 'a', ['z'], (text, from, to) => renameStepId(text, from, to, NAMING))
  assert.equal(made.text, source)
  assert.match(made.reason!, /YAML view/)
})

test('editing a Gate keeps the `findings` of its answers', () => {
  const text = `steps:
  - id: g
    type: gate
    message: Blocked.
    answers:
      - { answer: wrong, findings: rejected } # mine
      - stop
`
  const at = ['steps', 0]
  const renamed = editYaml(text, { op: 'set', path: [...at, 'answers', 0, 'answer'], value: 'no' })
  const added = editYaml(renamed.text!, { op: 'insert', path: [...at, 'answers'], value: 'x' })
  const told = editYaml(added.text!, { op: 'set', path: [...at, 'message'], value: 'Still.' })
  assert.ok(told.text!.includes('- { answer: no, findings: rejected } # mine\n'), told.text!)
})
