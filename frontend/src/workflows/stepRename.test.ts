import assert from 'node:assert/strict'
import { test } from 'node:test'
import { editYaml } from './yamlEdit.ts'
import { namingFields, renameStepId } from './stepRename.ts'
import { NAMING, SCHEMA } from './testSchema.test.ts'

const FILE = `# The plan.
steps:
  - id: plan # keep me
    type: agent
    prompt: |
      Plan it. Thanks {{ task.title }}.
    output:
      type: object
      required: [size, items]
      properties:
        size: { type: string, enum: [small, large] }
        items: { type: array }
  - id: ask
    type: gate
    message: "Plan is {{plan.size}} and {{ plan.items }}, or {{ planner.x }}."
    answers: [yes, no]
  - id: by_size
    type: condition
    value: plan.size
    cases:
      small:
        - id: say
          type: notify
          message: 'Small: {{  plan.size  }}'
    otherwise: []
  - id: make
    type: task
    create: { from: plan.items, add: [x] }
    note: "See {{ plan.size }}"
  - id: fan
    type: delegate
    tasks: make
    approved_by: ask
    workflow: other
  - id: wait
    type: join
    delegate: fan
  - id: all
    type: combine
    join: wait
`

/** The file text after the rename, or why not. */
const renamed = (text: string, from: string, to: string): string => {
  const edits = renameStepId(text, from, to, NAMING)
  if (typeof edits === 'string') return `REFUSED: ${edits}`
  const result = editYaml(text, ...edits)
  assert.equal(result.reason, null)
  return result.text as string
}

test('the id and every reference to it are rewritten, the rest of the text and comments kept', () => {
  const text = renamed(FILE, 'plan', 'outline')
  assert.equal(
    text,
    FILE.replace('id: plan #', 'id: outline #')
      .replace('{{plan.size}} and {{ plan.items }}', '{{outline.size}} and {{ outline.items }}')
      .replace('{{  plan.size  }}', '{{  outline.size  }}')
      .replace('value: plan.size', 'value: outline.size')
      .replace('from: plan.items', 'from: outline.items')
      .replace('See {{ plan.size }}', 'See {{ outline.size }}'),
  )
})

test('a Step whose id only begins with the name is left alone', () => {
  assert.ok((renamed(FILE, 'plan', 'outline')).includes('{{ planner.x }}'))
})

test('Join, Combine and Delegate references follow', () => {
  assert.ok(renamed(FILE, 'fan', 'spread').includes('delegate: spread'))
  assert.ok(renamed(FILE, 'wait', 'gather').includes('join: gather'))
  assert.ok(renamed(FILE, 'make', 'create').includes('tasks: create'))
  assert.ok(renamed(FILE, 'ask', 'approve').includes('approved_by: approve'))
})

test('a rename to the same id changes nothing', () => {
  assert.deepEqual(renameStepId(FILE, 'plan', 'plan', NAMING), [])
})

test('an empty, not-allowed or taken id is refused', () => {
  for (const to of ['', '  ', '1a', 'a b', 'a.b', 'a{', '-x']) {
    assert.equal(typeof renameStepId(FILE, 'plan', to, NAMING), 'string', to)
  }
  assert.match(renameStepId(FILE, 'plan', 'ask', NAMING) as string, /already/)
  assert.match(renameStepId(FILE, 'plan', 'say', NAMING) as string, /already/)
})

test('a Step that is not there is refused', () => {
  assert.equal(typeof renameStepId(FILE, 'nope', 'x', NAMING), 'string')
})

test('a reference through an anchor is refused with a pointer to the YAML view', () => {
  const anchored = `steps:
  - id: a
    type: model
    output: { type: object, required: [x], properties: { x: { type: string } } }
  - id: b
    type: notify
    message: &m "Is {{ a.x }}"
  - id: c
    type: notify
    message: *m
`
  assert.match(renameStepId(anchored, 'a', 'z', NAMING) as string, /YAML view/)
  const alias = `steps:
  - &s
    id: a
    type: notify
    message: hi
`
  assert.match(renameStepId(alias, 'a', 'z', NAMING) as string, /YAML view/)
})

test('text that cannot be read is refused', () => {
  assert.equal(typeof renameStepId('steps: [', 'a', 'b', NAMING), 'string')
})

test('a reference in a block scalar keeps its lines', () => {
  const text = `steps:
  - id: a
    type: model
  - id: b
    type: agent
    prompt: |
      One {{ a.x }}
      # not a comment

      Two
`
  assert.equal(renamed(text, 'a', 'z'), text.replace('id: a', 'id: z').replace('{{ a.x }}', '{{ z.x }}'))
})

test('the fields that name a Step are read from the schema, nested ones by their path', () => {
  assert.deepEqual(NAMING, {
    // The block the five kinds that take `when` refer to.
    when: [['value']],
    agent: [['when', 'value'], ['settles', 'findings']],
    model: [['when', 'value']],
    condition: [['value']],
    task: [['when', 'value'], ['create', 'from']],
    notify: [['when', 'value']],
    delegate: [['tasks'], ['approved_by']],
    join: [['delegate']],
    combine: [['join']],
    merge: [
      ['reviewed'],
      ['reviewed', 'value'],
      ['reviewed', '*'],
      ['reviewed', '*', 'value'],
      ['tested'],
      ['tested', 'value'],
    ],
    repeat: [['until', 'value'], ['until', '*', 'value']],
    untilItem: [['value']],
    gate: [['when', 'value']],
  })
  assert.deepEqual(namingFields({ $defs: {} }), {})
})

test('every field the schema marks as naming a Step is followed by a rename', () => {
  for (const [kind, paths] of Object.entries(NAMING)) {
    for (const path of paths) {
      const value = path.length > 1 || kind === 'condition' ? 'plan.out' : 'plan'
      let nested: unknown = value
      for (const key of [...path].reverse()) nested = key === '*' ? [nested] : { [key]: nested }
      const text = `steps:\n  - { id: plan, type: agent }\n  - ${JSON.stringify({ id: 'x', type: kind, ...(nested as object) })}\n`
      const edits = renameStepId(text, 'plan', 'outline', NAMING)
      assert.ok(Array.isArray(edits), `${kind}.${path.join('.')}: ${String(edits)}`)
      const written = editYaml(text, ...edits)
      assert.ok(written.text?.includes(value.replace('plan', 'outline')), `${kind}.${path.join('.')}`)
    }
  }
  assert.ok(SCHEMA.$defs)
})
