import type { components } from '../api/schema'

export type Agent = components['schemas']['AgentRead']
export type Agents = components['schemas']['AgentsRead']

/** What a message calls an Agent that is not known yet, as while the list is still coming. */
export const UNKNOWN_AGENT_NAME = 'the Agent'

/** The Agent whose key `agents.default` is, if the list has it. */
export function defaultAgent(agents: Agents | undefined): Agent | undefined {
  return agents?.agents.find((agent) => agent.key === agents.default)
}

/**
 * The Agent of this key, such as a Session's own; with no key, or one the list lacks, the
 * default Agent.
 */
export function agentOf(agents: Agents | undefined, key?: string | null): Agent | undefined {
  return (key ? agents?.agents.find((agent) => agent.key === key) : undefined) ?? defaultAgent(agents)
}

/** What a message calls the Agent of this key, as `agentOf` finds it: its display name. */
export function agentName(agents: Agents | undefined, key?: string | null): string {
  return agentOf(agents, key)?.display_name ?? UNKNOWN_AGENT_NAME
}

/** The Agents that can be launched now, which a Start offers. */
export function installedAgents(agents: Agents | undefined): Agent[] {
  return agents?.agents.filter((agent) => agent.installed) ?? []
}

/**
 * What a message calls the Agents of these keys: the one name if they share it, else "the Agents".
 */
export function agentNames(agents: Agents | undefined, keys: (string | null | undefined)[]): string {
  const names = new Set(keys.map((key) => agentName(agents, key)))
  return names.size === 1 ? [...names][0] : 'the Agents'
}

/** What a Task's last conversation is called beside Resume: the Agent it ran on, such as "Codex conversation". */
export function conversationLabel(agents: Agents | undefined, key: string): string {
  return `${agentName(agents, key)} conversation`
}
