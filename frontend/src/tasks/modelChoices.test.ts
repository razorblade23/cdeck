import assert from 'node:assert/strict'
import { test } from 'node:test'
import { defaultModelOptions, modelGroups, NO_MODEL, optionValue, runModelLine } from './modelChoices.ts'

const claude = {
  agent: 'Claude Code',
  models: [
    { id: 'opus', label: 'Opus' },
    { id: 'sonnet', label: 'Sonnet' },
    { id: 'haiku', label: 'Haiku' },
  ],
}
const other = { agent: 'Other', models: [{ id: 'big', label: 'Big' }] }

test('each group offers Default first, then the Agent’s models', () => {
  const [group] = modelGroups({ default_model: null, agents: [claude] })
  assert.deepEqual(
    group.options.map((o) => o.value),
    [null, 'opus', 'sonnet', 'haiku'],
  )
  assert.deepEqual(
    group.options.slice(1).map((o) => o.label),
    ['Opus', 'Sonnet', 'Haiku'],
  )
})

test('the options are grouped by Agent', () => {
  const groups = modelGroups({ default_model: null, agents: [claude, other] })
  assert.deepEqual(
    groups.map((g) => g.agent),
    ['Claude Code', 'Other'],
  )
  assert.deepEqual(
    groups[1].options.map((o) => o.value),
    [null, 'big'],
  )
})

test('Default names the global default by its label', () => {
  const [group] = modelGroups({ default_model: 'opus', agents: [claude] })
  assert.equal(group.options[0].label, 'Default (Opus)')
})

test('Default with no global default is the Agent’s own', () => {
  const [group] = modelGroups({ default_model: null, agents: [claude] })
  assert.equal(group.options[0].label, "Default (Claude Code's own)")
})

test('a global default no Agent lists is named by its id', () => {
  const [group] = modelGroups({ default_model: 'gone', agents: [claude] })
  assert.equal(group.options[0].label, 'Default (gone)')
})

test('the Default model setting offers the Agent’s own first, then the models', () => {
  assert.deepEqual(defaultModelOptions({ default_model: 'opus', agents: [claude] }, 'opus'), [
    { value: null, label: "Claude Code's own" },
    { value: 'opus', label: 'Opus' },
    { value: 'sonnet', label: 'Sonnet' },
    { value: 'haiku', label: 'Haiku' },
  ])
})

test('the Default model setting still offers a saved model no Agent lists', () => {
  const options = defaultModelOptions({ default_model: 'gone', agents: [claude] }, 'gone')
  assert.deepEqual(options.slice(0, 2), [
    { value: null, label: "Claude Code's own" },
    { value: 'gone', label: 'gone' },
  ])
})

test('a select’s value stands for no model with an empty string', () => {
  assert.equal(optionValue(null), NO_MODEL)
  assert.equal(optionValue('opus'), 'opus')
})

test('a Run’s model line names its model by label', () => {
  assert.equal(runModelLine({ default_model: null, agents: [claude] }, 'sonnet'), 'Model: Sonnet')
})

test('a Run’s model line falls back to the id for an unlisted model, or before the models load', () => {
  assert.equal(runModelLine({ default_model: null, agents: [claude] }, 'gone'), 'Model: gone')
  assert.equal(runModelLine(undefined, 'sonnet'), 'Model: sonnet')
})

test('a Run dispatched with Default has no model line', () => {
  assert.equal(runModelLine({ default_model: 'opus', agents: [claude] }, null), null)
})
