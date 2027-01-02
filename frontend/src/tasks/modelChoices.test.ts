import assert from 'node:assert/strict'
import { test } from 'node:test'
import {
  agentModelGroup,
  defaultModelOptions,
  dispatchModelGroups,
  dispatchOptionValue,
  dispatchPickerGroups,
  fromDispatchOptionValue,
  NO_MODEL,
  optionValue,
  runModelLine,
  startChoice,
  startChoiceLine,
  startPickerGroups,
} from './modelChoices.ts'

const claude = {
  key: 'claude-code',
  agent: 'Claude Code',
  default_model: null as string | null,
  models: [
    { id: 'opus', label: 'Opus' },
    { id: 'sonnet', label: 'Sonnet' },
    { id: 'haiku', label: 'Haiku' },
  ],
}
const other = {
  key: 'other',
  agent: 'Other',
  default_model: null as string | null,
  models: [{ id: 'big', label: 'Big' }],
}
const codex = { key: 'codex', agent: 'Codex', default_model: null as string | null, models: [] }
const withDefault = (agent: typeof claude, default_model: string | null) => ({
  ...agent,
  default_model,
})

test('an Agent’s Default model setting offers its own first, then its models', () => {
  assert.deepEqual(defaultModelOptions(withDefault(claude, 'opus'), 'opus'), [
    { value: null, label: "Claude Code's own" },
    { value: 'opus', label: 'Opus' },
    { value: 'sonnet', label: 'Sonnet' },
    { value: 'haiku', label: 'Haiku' },
  ])
})

test('the Default model setting marks a saved model the Agent no longer lists', () => {
  const options = defaultModelOptions(withDefault(claude, 'gone'), 'gone')
  assert.deepEqual(options.slice(0, 2), [
    { value: null, label: "Claude Code's own" },
    { value: 'gone', label: 'gone (no longer offered)' },
  ])
})

test('an Agent with no models offers only its own in the Default model setting', () => {
  assert.deepEqual(defaultModelOptions(codex, null), [{ value: null, label: "Codex's own" }])
})

test('a select’s value stands for no model with an empty string', () => {
  assert.equal(optionValue(null), NO_MODEL)
  assert.equal(optionValue('opus'), 'opus')
})

test('a Run’s model line names its model by label', () => {
  assert.equal(runModelLine({ agents: [claude] }, 'sonnet'), 'Model: Sonnet')
})

test('a Run’s model line falls back to the id for an unlisted model, or before the models load', () => {
  assert.equal(runModelLine({ agents: [claude] }, 'gone'), 'Model: gone')
  assert.equal(runModelLine(undefined, 'sonnet'), 'Model: sonnet')
})

test('a Run Dispatched with Default has no model line', () => {
  assert.equal(runModelLine({ agents: [withDefault(claude, 'opus')] }, null), null)
})

test('a Start offers only the chosen Agent’s models, Default labelled with its own Default model', () => {
  const models = { agents: [withDefault(claude, 'sonnet'), other] }
  const group = agentModelGroup(models, 'claude-code')
  assert.deepEqual(
    group?.options.map((o) => o.value),
    [null, 'opus', 'sonnet', 'haiku'],
  )
  assert.deepEqual(
    group?.options.slice(1).map((o) => o.label),
    ['Opus', 'Sonnet', 'Haiku'],
  )
  assert.equal(group?.options[0].label, 'Default (Sonnet)')
  assert.equal(agentModelGroup(models, 'other')?.options[0].label, 'Default (Other’s own)'.replace('’', "'"))
})

test('a Default model that is no longer listed counts as unset for a Start', () => {
  const group = agentModelGroup({ agents: [withDefault(claude, 'gone')] }, 'claude-code')
  assert.equal(group?.options[0].label, "Default (Claude Code's own)")
})

test('an Agent that lists no models offers only Default at a Start', () => {
  const group = agentModelGroup({ agents: [codex] }, 'codex')
  assert.deepEqual(group?.options, [{ value: null, label: "Default (Codex's own)" }])
})

test('an Agent the list lacks has no group', () => {
  assert.equal(agentModelGroup({ agents: [claude] }, 'codex'), null)
})

const codexWithModels = {
  key: 'codex',
  agent: 'Codex',
  default_model: null as string | null,
  models: [{ id: 'gpt-5', label: 'GPT-5' }],
}

test('a Dispatch offers a group of models only for each Agent the Workflow uses, in its order', () => {
  const models = { agents: [claude, codexWithModels] }
  assert.deepEqual(
    dispatchModelGroups(models, ['codex', 'claude-code']).map((g) => g.key),
    ['codex', 'claude-code'],
  )
  const [only] = dispatchModelGroups(models, ['codex'])
  assert.deepEqual(only.options, [{ value: 'gpt-5', label: 'GPT-5' }])
  assert.deepEqual(dispatchModelGroups({ agents: [claude, codex] }, ['codex', 'missing']), [])
})

test('a Dispatch offers models for an Agent only a Delegate step’s resolve uses', () => {
  // The sheet lists it after the Agents the steps use, as for a Combine step’s resolve.
  const models = { agents: [claude, codexWithModels] }
  const groups = dispatchModelGroups(models, ['claude-code', 'codex'])
  assert.deepEqual(
    groups.map((g) => g.key),
    ['claude-code', 'codex'],
  )
  assert.deepEqual(groups[1].options, [{ value: 'gpt-5', label: 'GPT-5' }])
})

test('a Dispatch model holds its Agent in the option value, and Default none', () => {
  const choice = { agent: 'codex', model: 'org/gpt-5' }
  assert.deepEqual(fromDispatchOptionValue(dispatchOptionValue(choice)), choice)
  assert.equal(dispatchOptionValue(null), NO_MODEL)
  assert.equal(fromDispatchOptionValue(NO_MODEL), null)
})

test('a Run’s model line looks the label up among its own Agent’s models', () => {
  const clash = { ...codexWithModels, models: [{ id: 'sonnet', label: 'Codex Sonnet' }] }
  assert.equal(runModelLine({ agents: [claude, clash] }, 'sonnet', 'codex'), 'Model: Codex Sonnet')
  assert.equal(runModelLine({ agents: [claude, clash] }, 'sonnet', 'claude-code'), 'Model: Sonnet')
})

const labels = (groups: ReturnType<typeof startPickerGroups>) =>
  groups.map((group) => [group.heading, ...group.options.map((option) => option.label)])

test('a Start’s picker lists Default alone until the models are known', () => {
  assert.deepEqual(labels(startPickerGroups(undefined, 'claude-code', null)), [[null, 'Default']])
  assert.deepEqual(labels(startPickerGroups({ agents: [] }, 'claude-code', null)), [[null, 'Default']])
})

test('a Start’s picker keeps a chosen model that isn’t listed, after Default', () => {
  assert.deepEqual(labels(startPickerGroups({ agents: [other] }, 'other', 'gone')), [
    [null, "Default (Other's own)", 'gone', 'Big'],
  ])
  assert.deepEqual(labels(startPickerGroups(undefined, 'other', 'gone')), [[null, 'Default', 'gone']])
})

test('the Dispatch sheet’s picker has Default by itself, then each Agent’s models', () => {
  const models = { agents: [claude, other] }
  assert.deepEqual(labels(dispatchPickerGroups(models, ['claude-code', 'other'], null)), [
    [null, 'Default'],
    ['Claude Code', 'Opus', 'Sonnet', 'Haiku'],
    ['Other', 'Big'],
  ])
  // With one Agent there is nothing to tell apart.
  assert.deepEqual(labels(dispatchPickerGroups(models, ['other'], null)), [
    [null, 'Default'],
    [null, 'Big'],
  ])
  const gone = { agent: 'other', model: 'gone' }
  assert.deepEqual(labels(dispatchPickerGroups(models, ['other'], gone))[0], [null, 'Default', 'gone'])
})

const agents = {
  default: 'claude-code',
  agents: [
    { key: 'claude-code', display_name: 'Claude Code', installed: true },
    { key: 'other', display_name: 'Other', installed: true },
  ],
} as Parameters<typeof startChoice>[0]

test('the choice for a Start names only what isn’t the default, a model by its label', () => {
  const models = { agents: [claude, other] }
  assert.equal(startChoice(agents, models, null, null), null)
  assert.equal(startChoice(agents, models, 'claude-code', null), null)
  assert.equal(startChoice(agents, models, 'other', null), 'Other')
  assert.equal(startChoice(agents, models, 'other', 'big'), 'Other · Big')
  assert.equal(startChoice(agents, models, null, 'sonnet'), 'Sonnet')
  assert.equal(startChoice(agents, undefined, null, 'sonnet'), 'sonnet')
})

test('a Card says what Start, or Start fresh beside Resume, will use', () => {
  assert.equal(startChoiceLine('start', 'Other · Big'), 'Starts with Other · Big')
  assert.equal(startChoiceLine('resume', 'Other · Big'), 'Start fresh uses Other · Big')
  assert.equal(startChoiceLine('start', null), null)
})
