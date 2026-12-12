import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { apiGet, apiPut } from '../api/client'
import { agentName, agentNames, agentOf, type Agents } from './agents'

export const AGENTS_KEY = ['agents']

/**
 * The Agents cdeck knows, which are installed, and the default. They change as the server is
 * restarted, and the default as the user sets it.
 */
export function useAgents() {
  return useQuery({
    queryKey: AGENTS_KEY,
    queryFn: () => apiGet<Agents>('/agents'),
    staleTime: Infinity,
  })
}

/** Sets the default Agent, which a Start with no Agent chosen opens. */
export function useSetDefaultAgent() {
  const queryClient = useQueryClient()
  return useMutation({
    mutationFn: (agent: string) => apiPut<void>('/default-agent', { agent }),
    onSuccess: () => queryClient.invalidateQueries({ queryKey: AGENTS_KEY }),
  })
}

/**
 * What messages call an Agent: the one of this key, such as a Session's own, else the default
 * Agent.
 */
export function useAgentName(agentKey?: string | null): string {
  return agentName(useAgents().data, agentKey)
}

/** What messages call the Agents of these keys, such as of several Sessions. */
export function useAgentNames(agentKeys: (string | null | undefined)[]): string {
  return agentNames(useAgents().data, agentKeys)
}

/**
 * The tmux keys that type a newline into the prompt of the Agent of this key, such as a Session's
 * own, else of the default Agent, once known.
 */
export function useNewlineKeys(agentKey?: string | null): string[] | undefined {
  return agentOf(useAgents().data, agentKey)?.newline_keys
}
