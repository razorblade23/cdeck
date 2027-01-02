import { agentOf, type Agents } from '../agents/agents.ts'
import type { components } from '../api/schema'

export type Models = components['schemas']['ModelsRead']

/** One choice of model: an id, or null for the default. */
export type ModelOption = { value: string | null; label: string }

/** An Agent's choices: Default first, then its models. */
export type ModelGroup = { agent: string; options: ModelOption[] }

/** How a picker or a `<select>` holds null, for which it has no value of its own. */
export const NO_MODEL = ''

export const optionValue = (model: string | null): string => model ?? NO_MODEL
export const fromOptionValue = (value: string): string | null => (value === NO_MODEL ? null : value)

/** What an Agent runs with no model chosen and no global default. */
const agentsOwn = (agent: string) => `${agent}'s own`

/** An Agent as the models endpoint lists it, with its models and its own Default model. */
export type AgentModels = Models['agents'][number]

/** The label of a model by its id, or the id itself for one that no Agent lists. */
function modelLabel(models: Models, id: string, agentKey?: string | null): string {
  const asked = agentKey ? models.agents.filter((a) => a.key === agentKey) : []
  for (const { models: listed } of asked.length > 0 ? asked : models.agents) {
    const found = listed.find((m) => m.id === id)
    if (found) return found.label
  }
  return id
}

/** The line naming the model a Run was Dispatched with, or null for Default. */
export function runModelLine(
  models: Models | undefined,
  model: string | null,
  agentKey?: string | null,
): string | null {
  if (model === null) return null
  return `Model: ${models ? modelLabel(models, model, agentKey) : model}`
}

/** A Dispatch model with the Agent it belongs to. */
export type DispatchModel = { agent: string; model: string }

/**
 * The models a Dispatch offers, one group of models per Agent of these keys that the Workflow's
 * Agent steps use, in that order. Default is not among them: it is one choice for all. An Agent
 * that isn't listed, or lists no models, has no group.
 */
export function dispatchModelGroups(
  models: Models,
  agentKeys: string[],
): (ModelGroup & { key: string })[] {
  return agentKeys.flatMap((key) => {
    const found = models.agents.find((a) => a.key === key)
    return found && found.models.length > 0 
      ? [{ key, agent: found.agent, options: found.models.map(toOption) }]
      : []
  })
}

/** How a picker holds a Dispatch model: the Agent's key, a slash, the id. Default is NO_MODEL. */
export const dispatchOptionValue = (choice: DispatchModel | null): string =>
  choice ? `${choice.agent}/${choice.model}` : NO_MODEL

export function fromDispatchOptionValue(value: string): DispatchModel | null {
  const slash = value.indexOf('/')
  return value === NO_MODEL || slash < 0
    ? null
    : { agent: value.slice(0, slash), model: value.slice(slash + 1) }
}

/** The choices of a picker under one heading, or under none. */
export type PickerGroup = {
  key: string
  heading: string | null
  options: { value: string; label: string }[]
}

/**
 * What the model picker of a Start lists for the Agent of this key. Before the models are known, or
 * where they can't be read, Default alone. A chosen model that isn't listed stays, after Default.
 */
export function startPickerGroups(
  models: Models | undefined,
  agentKey: string,
  chosen: string | null,
): PickerGroup[] {
  const found = (models && agentModelGroup(models, agentKey)?.options) || []
  const options = found.length > 0 ? found : [{ value: null, label: 'Default' }]
  const unlisted = chosen !== null && !options.some((option) => option.value === chosen)
  const [first, ...rest] = options
  const shown = [first, ...(unlisted ? [{ value: chosen, label: chosen }] : []), ...rest]
  return [
    {
      key: '',
      heading: null,
      options: shown.map(({ value, label }) => ({ value: optionValue(value), label })),
    },
  ]
}

/**
 * What the Dispatch sheet's model picker lists: Default by itself, then the models of the Agents of
 * these keys, each Agent's under its name unless only one has any. A chosen model that isn't listed
 * stays, after Default.
 */
export function dispatchPickerGroups(
  models: Models | undefined,
  agentKeys: string[],
  chosen: DispatchModel | null,
): PickerGroup[] {
  const listed = (models ? dispatchModelGroups(models, agentKeys) : []).map((group, _, all) => ({
    key: group.key,
    heading: all.length > 1 ? group.agent : null,
    options: group.options.map((option) => ({
      value: `${group.key}/${option.value}`,
      label: option.label,
    })),
  }))
  const current = dispatchOptionValue(chosen)
  const unlisted =
    chosen !== null && !listed.some((group) => group.options.some((o) => o.value === current))
  return [
    {
      key: '',
      heading: null,
      options: [
        { value: NO_MODEL, label: 'Default' },
        ...(unlisted ? [{ value: current, label: chosen.model }] : []),
      ],
    },
    ...listed,
  ]
}

/**
 * The Agent and model chosen for a Start, such as "Codex · GPT-5", without those that are the
 * default: null where both are. A model goes by its label, or by its id until that is known.
 */
export function startChoice(
  agents: Agents | undefined,
  models: Models | undefined,
  agentKey: string | null,
  model: string | null,
): string | null {
  const agent = agentOf(agents, agentKey)
  const parts = [
    agentKey !== null && agentKey !== agents?.default ? agent?.display_name : null,
    model !== null ? (models ? modelLabel(models, model, agent?.key) : model) : null,
  ]
  return parts.filter(Boolean).join(' · ') || null
}

/** The line that says what was chosen, for a Card that offers this; null for the defaults. */
export function startChoiceLine(offer: 'start' | 'resume', choice: string | null): string | null {
  if (choice === null) return null
  return offer === 'resume' ? `Start fresh uses ${choice}` : `Starts with ${choice}`
}

/** One Agent's choices: Default first, labelled with what it resolves to, then its models. */
function groupOf({ agent, models: listed, default_model: stored }: AgentModels): ModelGroup {
  const offered = listed.find((m) => m.id === stored)
  return {
    agent,
    options: [
      { value: null, label: `Default (${offered ? offered.label : agentsOwn(agent)})` },
      ...listed.map(toOption),
    ],
  }
}

/**
 * The choices of the one Agent of this key, as a Start offers them: Default, then that Agent's
 * models only. An Agent that lists none offers only Default. Null if the Agent isn't listed.
 */
export function agentModelGroup(models: Models, agentKey: string): ModelGroup | null {
  const found = models.agents.find((a) => a.key === agentKey)
  return found ? groupOf(found) : null
}

/**
 * The choices of one Agent's Default model: none, so the Agent's own, then its models. A `current`
 * model the Agent no longer lists is offered too, marked as such, so that a select can still show
 * it. An Agent that lists no models offers only the first.
 */
export function defaultModelOptions(agent: AgentModels, current: string | null): ModelOption[] {
  const unlisted = current !== null && !agent.models.some((m) => m.id === current)
  return [
    { value: null, label: agentsOwn(agent.agent) },
    ...(unlisted ? [{ value: current, label: `${current} (no longer offered)` }] : []),
    ...agent.models.map(toOption),
  ]
}

const toOption = (m: { id: string; label: string }): ModelOption => ({ value: m.id, label: m.label })
