import assert from 'node:assert/strict'
import { readFileSync } from 'node:fs'
import { test } from 'node:test'
import { parse } from 'yaml'
import { type Edit, editYaml, whyNotEditable } from './yamlEdit.ts'

const triage = readFileSync(
  new URL('../../../docs/workflows/triage.yaml', import.meta.url),
  'utf8',
)

const edited = (text: string, ...edits: Edit[]): string => {
  const result = editYaml(text, ...edits)
  assert.equal(result.reason, null)
  return result.text!
}

/** The reference file with one stretch of it, found once, written otherwise. */
const triageWith = (written: string, instead: string): string => {
  assert.equal(triage.split(written).length, 2, `once in the file: ${written}`)
  return triage.replace(written, () => instead)
}

// Paths into the reference Workflow.
const NEEDS_INFO = ['steps', 1, 'cases', 'needs_info']
const ASK = [...NEEDS_INFO, 1]
const TELL_QUESTIONS = [...NEEDS_INFO, 2]
const APPROVE = ['steps', 1, 'cases', 'ready_for_agent', 0]
const LABEL_BUG = [...NEEDS_INFO, 0, 'cases', 'bug', 0]

test('a scalar is replaced where it stands, in the quoting it had', () => {
  assert.equal(
    edited(triage, {
      op: 'set',
      path: [...TELL_QUESTIONS, 'message'],
      value: '{{ task.title }}: "look"',
    }),
    triageWith(
      '"{{ task.title }}: triage has questions"',
      '"{{ task.title }}: \\"look\\""',
    ),
  )
  assert.equal(
    edited("a: 'x' # why\nb: y\n", { op: 'set', path: ['a'], value: "it's" }),
    "a: 'it''s' # why\nb: y\n",
  )
  assert.equal(
    edited('a: x  # why\nb: y\n', { op: 'set', path: ['a'], value: 'z w' }),
    'a: z w  # why\nb: y\n',
  )
})

test('an edit that changes nothing leaves the text as it was', () => {
  const message = '{{ task.title }}: triage has questions'
  assert.equal(
    edited(
      triage,
      { op: 'set', path: [...TELL_QUESTIONS, 'message'], value: message },
      { op: 'set', path: [...APPROVE, 'answers'], value: ['go', 'no'] },
      { op: 'set', path: ['grants', 'tests'], value: { unix_sockets: true, command_minutes: 15 } },
      { op: 'remove', path: [...ASK, 'nothing'] },
      { op: 'remove', path: ['nothing', 'at', 'all'] },
    ),
    triage,
  )
})

test('text that would be read as something else is quoted', () => {
  const quoted = [
    '010', '0o10', '0x1F', '1:30', '1_000', '1e3', '.5', '.inf', '2020-01-01', 'null', 'Null', '~',
    'true', 'FALSE', '<<', '=', '', ' a', 'a ', 'a: b', 'a #b', '- a', '[a]', '{{ x }}', '*a', '&a',
    '!a', '|', '>', '%a', '@a', '"a', "'a", 'a:', '+1', '-0b1', '1.', '2020-1-1 10:00:00',
  ]
  for (const value of quoted) {
    assert.equal(
      edited('a: x\n', { op: 'set', path: ['a'], value }),
      `a: ${JSON.stringify(value)}\n`,
      value,
    )
  }
  for (const value of ['yes', 'no', 'on', 'off', 'ready-for-agent', 'a, b', 'is it?']) {
    assert.equal(edited('a: x\n', { op: 'set', path: ['a'], value }), `a: ${value}\n`, value)
  }
  // Inside `[]` or `{}`, a comma or a question mark would end the value.
  for (const value of ['a, b', 'is it?', 'a:b', 'a}']) {
    assert.equal(
      edited('a: [x]\n', { op: 'set', path: ['a', 0], value }),
      `a: [${JSON.stringify(value)}]\n`,
      value,
    )
  }
  // PyYAML takes these as ends of lines, so they are written as escapes.
  assert.equal(
    edited('a: x\n', { op: 'set', path: ['a'], value: 'a\u2028b\u0085' }),
    'a: "a\\u2028b\\u0085"\n',
  )
})

test('numbers and booleans are written as such', () => {
  assert.equal(
    edited(triage, { op: 'set', path: ['grants', 'tests', 'command_minutes'], value: 20 }),
    triageWith('command_minutes: 15', 'command_minutes: 20'),
  )
  assert.equal(
    edited(triage, { op: 'set', path: ['steps', 0, 'changes_files'], value: true }),
    triageWith('changes_files: false', 'changes_files: true'),
  )
})

test('a literal block keeps its style, indentation and what follows', () => {
  assert.equal(
    edited('- message: |\n    one\n    two # not a comment\n\n  id: a\n', {
      op: 'set',
      path: [0, 'message'],
      value: 'three\n\n  four\n',
    }),
    '- message: |\n    three\n\n      four\n\n  id: a\n',
  )
  assert.equal(
    edited('a: |- # why\n  one\nb: 2\n', { op: 'set', path: ['a'], value: 'x' }),
    'a: |- # why\n  x\nb: 2\n',
  )
})

test('a folded block is folded again, reading as what was given', () => {
  const value = `${'word '.repeat(30)}end.\nA second paragraph line.`
  const text = edited(triage, { op: 'set', path: ['description'], value })
  const [before, after] = triage.split(/description: >-\n(?: {2}.*\n)+/)
  assert.ok(text.startsWith(`${before}description: >-\n  word word`))
  assert.ok(text.includes('end.\n\n  A second paragraph line.\n# Projects are named'))
  assert.ok(text.endsWith(after))
  const block = text.slice(text.indexOf('description:'), text.indexOf('# Projects are named'))
  assert.ok(block.split('\n').every((line) => line.length <= 100))
})

test('text of several lines becomes a literal block', () => {
  assert.equal(
    edited(triage, { op: 'set', path: [...APPROVE, 'message'], value: 'One.\nTwo.' }),
    triageWith(
      'message: "{{ task.title }}: triage says it is ready for an agent. Post the brief and implement it?"',
      'message: |-\n            One.\n            Two.',
    ),
  )
  // The comment of the line goes to the block's first line, and is no part of the text.
  assert.equal(
    edited('a: x # why\nb: y\n', { op: 'set', path: ['a'], value: '1\n2\n' }),
    'a: | # why\n  1\n  2\nb: y\n',
  )
  // Inside `{}` there are no blocks.
  assert.equal(
    edited('- { id: a, message: x }\n', { op: 'set', path: [0, 'message'], value: '1\n2' }),
    '- { id: a, message: "1\\n2" }\n',
  )
  // A first line that is indented can't begin a block.
  assert.equal(
    edited('a: x\n', { op: 'set', path: ['a'], value: ' 1\n2' }),
    'a: " 1\\n2"\n',
  )
})

test('a literal block becomes one line again, keeping its comment', () => {
  assert.equal(
    edited('a: "x"\nb: |- # why\n  1\n  2\n\nc: 3\n', { op: 'set', path: ['b'], value: '' }),
    'a: "x"\nb: "" # why\n\nc: 3\n',
  )
})

test('a key that is absent is inserted after the last one', () => {
  assert.equal(
    edited(triage, { op: 'set', path: [...TELL_QUESTIONS, 'extra'], value: 'x' }),
    triageWith(
      'message: "{{ task.title }}: triage has questions"\n',
      'message: "{{ task.title }}: triage has questions"\n          extra: x\n',
    ),
  )
  // Into `{}`, with what holds it made as needed.
  assert.equal(
    edited(triage, { op: 'set', path: [...LABEL_BUG, 'comment'], value: 'Seen, thanks' }),
    triageWith(
      '{ id: label-bug-info, type: issue, add: [bug] }',
      '{ id: label-bug-info, type: issue, add: [bug], comment: "Seen, thanks" }',
    ),
  )
  assert.equal(
    edited('- id: a # one\n\n- id: b\n', { op: 'set', path: [0, 'limits', 'usd'], value: 5 }),
    '- id: a # one\n  limits:\n    usd: 5\n\n- id: b\n',
  )
  assert.equal(
    edited('a: {}\n', { op: 'set', path: ['a', 'b'], value: ['c'] }),
    'a: { b: [c] }\n',
  )
  assert.equal(edited('a: |\n  x\n', { op: 'set', path: ['b'], value: 'y' }), 'a: |\n  x\nb: y\n')
  assert.equal(edited('a: 1', { op: 'set', path: ['b'], value: '2\n3' }), 'a: 1\nb: |-\n  2\n  3')
})

test('a key written with no value is given one', () => {
  assert.equal(
    edited('a: # why\nb:\n', { op: 'set', path: ['a'], value: 'x' }),
    'a: x # why\nb:\n',
  )
  assert.equal(edited('a:\nb: 1\n', { op: 'set', path: ['a'], value: ['x'] }), 'a: [x]\nb: 1\n')
  assert.equal(
    edited('a: ~\n', { op: 'set', path: ['a', 'b'], value: 1 }),
    'a:\n  b: 1\n',
  )
})

test('a key is removed with its lines, and no other', () => {
  assert.equal(
    edited(triage, { op: 'remove', path: [...ASK, 'remove'] }),
    triageWith(
      'comment: "{{ triage.comment }}"\n          remove: [needs-triage]\n',
      'comment: "{{ triage.comment }}"\n',
    ),
  )
  assert.equal(
    edited(triage, { op: 'remove', path: ['description'] }),
    triage.replace(/description: >-\n(?: {2}.*\n)+/, ''),
  )
  assert.equal(
    edited(triage, { op: 'remove', path: [...LABEL_BUG, 'add'] }),
    triageWith(
      '{ id: label-bug-info, type: issue, add: [bug] }',
      '{ id: label-bug-info, type: issue }',
    ),
  )
  assert.equal(
    edited('- comment: x\n  id: a\n', { op: 'remove', path: [0, 'comment'] }),
    '- id: a\n',
  )
  assert.equal(edited('a: { b: 1, c: 2 }\n', { op: 'remove', path: ['a', 'b'] }), 'a: { c: 2 }\n')
  assert.equal(edited('a: { b: 1 }\n', { op: 'remove', path: ['a', 'b'] }), 'a: {}\n')
  assert.equal(edited('a:\n  b: 1\nc: 2\n', { op: 'remove', path: ['a', 'b'] }), 'a: {}\nc: 2\n')
})

test('comments of what is removed or rewritten are kept', () => {
  assert.equal(
    edited('a: 1\nb: x # about b\nc: 3\n', { op: 'remove', path: ['b'] }),
    'a: 1\n# about b\nc: 3\n',
  )
  assert.equal(
    edited('s:\n  - l:\n      # first\n      - x\n      - y # second\n    id: a\n', {
      op: 'remove',
      path: ['s', 0, 'l'],
    }),
    's:\n  - # first\n    # second\n    id: a\n',
  )
  assert.equal(
    edited('a: [x, # one\n  y]\n', { op: 'remove', path: ['a', 0] }),
    'a: [ # one\n  y]\n',
  )
})

test('an item of a list is set, added or removed, in the style of the list', () => {
  const answers = [...APPROVE, 'answers']
  assert.equal(
    edited(triage, { op: 'set', path: [...answers, 1], value: 'later' }),
    triageWith('answers: [go, no]', 'answers: [go, later]'),
  )
  assert.equal(
    edited(triage, { op: 'insert', path: answers, value: 'later' }),
    triageWith('answers: [go, no]', 'answers: [go, no, later]'),
  )
  assert.equal(
    edited(triage, { op: 'insert', path: answers, index: 0, value: 'later' }),
    triageWith('answers: [go, no]', 'answers: [later, go, no]'),
  )
  assert.equal(
    edited(triage, { op: 'remove', path: [...answers, 0] }),
    triageWith('answers: [go, no]', 'answers: [no]'),
  )
  const block = 'l:\n  # about a\n  - a # a\n  - b\nm: 1\n'
  assert.equal(
    edited(block, { op: 'insert', path: ['l'], value: 'c' }),
    'l:\n  # about a\n  - a # a\n  - b\n  - c\nm: 1\n',
  )
  assert.equal(
    edited(block, { op: 'insert', path: ['l'], index: 1, value: 'c' }),
    'l:\n  # about a\n  - a # a\n  - c\n  - b\nm: 1\n',
  )
  assert.equal(
    edited(block, { op: 'remove', path: ['l', 0] }),
    'l:\n  # about a\n  # a\n  - b\nm: 1\n',
  )
  assert.equal(edited(block, { op: 'remove', path: ['l', 1] }), 'l:\n  # about a\n  - a # a\nm: 1\n')
  assert.equal(
    edited('l: []\n', { op: 'insert', path: ['l'], value: 'a' }),
    'l: [a]\n',
  )
  // A list that isn't there yet is made.
  assert.equal(
    edited('- id: a\n', { op: 'insert', path: [0, 'add'], value: 'bug' }),
    '- id: a\n  add: [bug]\n',
  )
})

test('a mapping is inserted as an item of a list of them', () => {
  assert.equal(
    edited('steps:\n  - id: a\n    type: gate\nm: 1\n', {
      op: 'insert',
      path: ['steps'],
      value: { id: 'b', type: 'notify', message: '' },
    }),
    'steps:\n  - id: a\n    type: gate\n  - id: b\n    type: notify\n    message: ""\nm: 1\n',
  )
})

test('a whole list or mapping is set by what differs in it', () => {
  const block = 'l:\n  - a # a\n  - b # b\n  - c # c\n'
  assert.equal(
    edited(block, { op: 'set', path: ['l'], value: ['a', 'x', 'c', 'd'] }),
    'l:\n  - a # a\n  - x # b\n  - c # c\n  - d\n',
  )
  assert.equal(
    edited(block, { op: 'set', path: ['l'], value: ['a', 'c'] }),
    'l:\n  - a # a\n  # b\n  - c # c\n',
  )
  assert.equal(
    edited(triage, { op: 'set', path: ['grants', 'python', 'domains'], value: ['pypi.org'] }),
    triageWith('domains: [pypi.org, files.pythonhosted.org]', 'domains: [pypi.org]'),
  )
  assert.equal(
    edited(triage, {
      op: 'set',
      path: ['grants', 'tests'],
      value: { command_minutes: 20, web_tools: true },
    }),
    triageWith(
      '    unix_sockets: true\n    command_minutes: 15\n',
      '    command_minutes: 20\n    web_tools: true\n',
    ),
  )
  // From one sort of value to another.
  assert.equal(edited('a: x # why\n', { op: 'set', path: ['a'], value: ['x'] }), 'a: [x] # why\n')
  assert.equal(edited('a:\n  - x\nb: 1\n', { op: 'set', path: ['a'], value: 'x' }), 'a:\n  x\nb: 1\n')
})

test('a key of a mapping is renamed, its value untouched', () => {
  assert.equal(
    edited(triage, { op: 'rename', path: ['grants', 'tests'], to: 'checks' }),
    triageWith('  tests:\n', '  checks:\n'),
  )
  assert.equal(edited('a: { b: 1 }\n', { op: 'rename', path: ['a', 'b'], to: '1' }), 'a: { "1": 1 }\n')
  assert.match(editYaml(triage, { op: 'rename', path: ['grants', 'node'], to: 'tests' }).reason!, /./)
})

test('what an anchor or an alias has a part in is left to the YAML view', () => {
  const text = `a: &m
  message: x
b: *m
c: { message: &t y, other: z }
d: *t
e: { list: [*t] }
`
  const refused: Edit[] = [
    { op: 'set', path: ['a', 'message'], value: 'n' }, // inside an anchored mapping
    { op: 'set', path: ['b', 'message'], value: 'n' }, // through an alias
    { op: 'set', path: ['b'], value: 'n' }, // an alias itself
    { op: 'set', path: ['c', 'message'], value: 'n' }, // an anchored value
    { op: 'remove', path: ['c'] }, // holds an anchor
    { op: 'remove', path: ['e', 'list'] }, // holds an alias
    { op: 'insert', path: ['a', 'new'], value: 'n' },
    { op: 'rename', path: ['b', 'message'], to: 'n' },
  ]
  for (const edit of refused) {
    const result = editYaml(text, edit)
    assert.equal(result.text, null, JSON.stringify(edit))
    assert.match(result.reason!, /anchor.*YAML view/, JSON.stringify(edit))
  }
  // Beside them, the tree may edit.
  assert.equal(
    edited(text, { op: 'set', path: ['c', 'other'], value: 'n' }),
    text.replace('other: z', 'other: n'),
  )
  assert.equal(
    edited(text, { op: 'set', path: ['c', 'message'], value: 'y' }),
    text,
  )
})

test('whether something can be edited is told beforehand', () => {
  assert.equal(whyNotEditable('a: &x 1\nb: *x\nc: 2\n', ['c']), null)
  assert.equal(whyNotEditable('a: 1\n', ['b', 'c']), null)
  assert.match(whyNotEditable('a: &x 1\nb: *x\n', ['b'])!, /anchor/)
  assert.match(whyNotEditable('a: &x 1\nb: *x\n', ['a'])!, /anchor/)
})

test('text that is not YAML is not edited', () => {
  assert.match(editYaml('a: [\n', { op: 'set', path: ['a'], value: 'x' }).reason!, /YAML view/)
})

test('every field of the reference Workflow can be removed or changed, comments kept', () => {
  // `## Agent brief` is text of a prompt, not a comment.
  const comments = triage.match(/(?<=^ *)#(?!#).*$/gm)!
  assert.equal(comments.length, 12)
  const paths: (string | number)[][] = []
  const visit = (value: unknown, path: (string | number)[]) => {
    if (path.length) paths.push(path)
    if (typeof value !== 'object' || value === null) return
    for (const [key, item] of Object.entries(value)) {
      visit(item, [...path, Array.isArray(value) ? Number(key) : key])
    }
  }
  visit(parse(triage), [])
  for (const path of paths) {
    for (const edit of [
      { op: 'remove', path },
      { op: 'set', path, value: 'changed' },
      { op: 'set', path, value: 'two\nlines' },
      { op: 'set', path: [...path.slice(0, -1), 'added'], value: ['new'] },
    ] satisfies Edit[]) {
      // Only a mapping takes a new key.
      if (edit.path.at(-1) === 'added' && typeof path.at(-1) === 'number') continue
      const text = edited(triage, edit)
      for (const comment of comments) assert.ok(text.includes(comment), `${comment}: ${JSON.stringify(edit)}\n${text}`)
    }
  }
})
