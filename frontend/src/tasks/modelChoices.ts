import type { components } from '../api/schema'

export type Models = components['schemas']['ModelsRead']

/** One choice of model: an id, or null for the default. */
export type ModelOption = { value: string | null; label: string }

/** An Agent's choices: Default first, then its models. */
export type ModelGroup = { agent: string; options: ModelOption[] }

/** How a `<select>` holds null, for which it has no value of its own. */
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

/** How a `<select>` holds a Dispatch model: the Agent's key, a slash, the id. Default is NO_MODEL. */
export const dispatchOptionValue = (choice: DispatchModel | null): string =>
  choice ? `${choice.agent}/${choice.model}` : NO_MODEL

export function fromDispatchOptionValue(value: string): DispatchModel | null {
  const slash = value.indexOf('/')
  return value === NO_MODEL || slash < 0
    ? null
    : { agent: value.slice(0, slash), model: value.slice(slash + 1) }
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
