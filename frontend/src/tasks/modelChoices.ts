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

/** The label of a model by its id, or the id itself for one that no Agent lists. */
function modelLabel(models: Models, id: string): string {
  for (const { models: listed } of models.agents) {
    const found = listed.find((m) => m.id === id)
    if (found) return found.label
  }
  return id
}

/** The line naming the model a Run was dispatched with, or null for Default. */
export function runModelLine(models: Models | undefined, model: string | null): string | null {
  if (model === null) return null
  return `Model: ${models ? modelLabel(models, model) : model}`
}

/**
 * The choices a model picker offers, one group per Agent. Default comes first, labelled with what
 * it resolves to: the global default model, or else the Agent's own.
 */
export function modelGroups(models: Models): ModelGroup[] {
  return models.agents.map(({ agent, models: listed }) => {
    const resolved =
      models.default_model === null ? agentsOwn(agent) : modelLabel(models, models.default_model)
    return {
      agent,
      options: [
        { value: null, label: `Default (${resolved})` },
        ...listed.map(toOption),
      ],
    }
  })
}

/**
 * The choices of the global Default model: none, so the Agent's own, then every model. A `current`
 * model that no Agent lists is offered too, by its id, so that a select can still show it.
 */
export function defaultModelOptions(models: Models, current: string | null): ModelOption[] {
  const none = models.agents.length === 1 ? agentsOwn(models.agents[0].agent) : "Each Agent's own"
  const listed = models.agents.flatMap((a) => a.models.map(toOption))
  const unlisted = current !== null && !listed.some((o) => o.value === current)
  return [
    { value: null, label: none },
    ...(unlisted ? [{ value: current, label: current }] : []),
    ...listed,
  ]
}

const toOption = (m: { id: string; label: string }): ModelOption => ({ value: m.id, label: m.label })
