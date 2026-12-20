import { useQueries, useQuery, useQueryClient } from '@tanstack/react-query'
import { apiGet } from '../api/client'
import type { Project } from '../projects/api'
import { skillListingOptions } from '../settings/api'
import { needWarnings, type StartingPoint } from './startingPoints'

const AGENT = 'claude-code'

/** Every Starting point cdeck ships, with its description and needs. */
export function useStartingPoints() {
  return useQuery({
    queryKey: ['starting-points'],
    queryFn: () => apiGet<StartingPoint[]>('/starting-points'),
    staleTime: Infinity,
  })
}

/**
 * What the Starting point needs that the Projects chosen lack. The skills each Project lists are
 * asked of the Agent, so only for a Starting point that names some; until they are known, or
 * where they can't be listed, they are not warned about.
 */
export function useNeedWarnings(point: StartingPoint | undefined, chosen: Project[]) {
  const queryClient = useQueryClient()
  const wantsSkills = !!point && point.needs.skills.length > 0 && chosen.length > 0
  const listings = useQueries({
    queries: [null, ...chosen.map((p) => p.id)].map((projectId) => ({
      ...skillListingOptions(queryClient, projectId, AGENT),
      enabled: wantsSkills,
    })),
  })
  const global = listings[0]?.data
  return needWarnings(
    point,
    chosen.map((p, i) => {
      const own = listings[i + 1]?.data
      return {
        name: p.name,
        parallelSessions: p.parallel_sessions,
        skills: global && own ? new Set([...global, ...own].map((s) => s.name)) : null,
      }
    }),
  )
}
