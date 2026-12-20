import assert from 'node:assert/strict'
import { test } from 'node:test'
import { kindChoices, type KindSchema } from './kindChoices.ts'

const def = (group: string, what: string) => ({
  'x-group': group,
  description: `${what} does.`,
  'x-use-when': `You want ${what}.`,
})

const schema: KindSchema = {
  'x-groups': ['Work', 'Decide', 'Record', 'Child Tasks', 'Ship'],
  $defs: {
    step: { properties: { type: { enum: ['agent', 'model', 'condition', 'notify', 'delegate', 'merge'] } } },
    agent: def('Work', 'an agent'),
    model: def('Work', 'a model'),
    condition: def('Decide', 'a branch'),
    notify: def('Record', 'a ping'),
    delegate: def('Child Tasks', 'children'),
    merge: def('Ship', 'a merge'),
  },
}

test('the kinds come in the schema groups, in its order, each with its description and use-when', () => {
  const groups = kindChoices(schema, ['agent', 'model', 'condition', 'notify', 'merge'])
  assert.deepEqual(
    groups.map((g) => [g.group, g.kinds.map((k) => k.kind)]),
    [
      ['Work', ['agent', 'model']],
      ['Decide', ['condition']],
      ['Record', ['notify']],
      ['Ship', ['merge']],
    ],
  )
  assert.deepEqual(groups[0].kinds[0], {
    kind: 'agent',
    label: 'Agent step',
    description: 'an agent does.',
    useWhen: 'You want an agent.',
  })
})

test('a kind the editor cannot add is left out, and so is a group left empty by it', () => {
  const groups = kindChoices(schema, ['agent'])
  assert.deepEqual(groups.map((g) => g.group), ['Work'])
  assert.deepEqual(groups[0].kinds.map((k) => k.kind), ['agent'])
})
