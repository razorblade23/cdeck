import { useQuery } from '@tanstack/react-query'
import { apiGet } from '../api/client'
import { agentName, defaultAgent, type Agents } from './agents'

export const AGENTS_KEY = ['agents']

/** The Agents cdeck knows, and the default. They change only as the server is restarted. */
export function useAgents() {
  return useQuery({
    queryKey: AGENTS_KEY,
    queryFn: () => apiGet<Agents>('/agents'),
    staleTime: Infinity,
  })
}

/** What messages call the Agent a Session runs: for now the default Agent. */
export function useAgentName(): string {
  return agentName(useAgents().data)
}

/** The tmux keys that type a newline into the Agent's prompt, once known. */
export function useNewlineKeys(): string[] | undefined {
  return defaultAgent(useAgents().data)?.newline_keys
}
