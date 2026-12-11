import type { components } from '../api/schema'

export type Agent = components['schemas']['AgentRead']
export type Agents = components['schemas']['AgentsRead']

/** What a message calls an Agent that is not known yet, as while the list is still coming. */
export const UNKNOWN_AGENT_NAME = 'the Agent'

/** The Agent whose key `agents.default` is, if the list has it. */
export function defaultAgent(agents: Agents | undefined): Agent | undefined {
  return agents?.agents.find((agent) => agent.key === agents.default)
}

/** What a message calls the default Agent: its display name. */
export function agentName(agents: Agents | undefined): string {
  return defaultAgent(agents)?.display_name ?? UNKNOWN_AGENT_NAME
}
