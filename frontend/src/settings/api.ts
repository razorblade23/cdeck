import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { apiGet, apiPost, apiPut } from '../api/client'
import type { components } from '../api/schema'
import { MODELS_KEY } from '../tasks/api'

export type Skill = components['schemas']['SkillRead']
export type StarterSkill = components['schemas']['StarterSkillRead']
export type StarterSkillSet = components['schemas']['StarterSkillSet']
export type DefaultModelSet = components['schemas']['DefaultModelSet']

export const SKILL_LISTING_KEY = 'skill-listing'
const STARTER_SKILLS_KEY = ['starter-skills']

/**
 * The skills Claude Code lists: the global ones, or with a Project's id those listed only in its
 * directory. They are listed when this appears, which runs Claude Code, so never again by
 * itself, and not kept once it is gone.
 */
export function useSkillListing(projectId: number | null) {
  const queryClient = useQueryClient()
  return useQuery({
    queryKey: [SKILL_LISTING_KEY, projectId],
    queryFn: async () => {
      try {
        // A POST, as it runs Claude Code and can change what cdeck saves.
        return await apiPost<Skill[]>(
          projectId === null ? '/skills' : `/projects/${projectId}/skills`,
          undefined,
        )
      } finally {
        // A listing, a failed one too, can remove Starter skills of Projects, so they are read
        // again before it is shown. The invalidation replaces a read under way, except a first
        // one, which it would wait for though that may have been answered before the removal.
        // So a first read is cancelled: silently, and not awaited before the invalidation, so
        // that whoever waits for it, such as a Start, is handed on to the new read.
        if (queryClient.getQueryData(STARTER_SKILLS_KEY) === undefined) {
          void queryClient.cancelQueries({ queryKey: STARTER_SKILLS_KEY }, { silent: true })
        }
        await queryClient.invalidateQueries({ queryKey: STARTER_SKILLS_KEY })
      }
    },
    gcTime: 0,
    staleTime: Infinity,
    retry: false,
    refetchInterval: false,
    refetchOnWindowFocus: false,
    refetchOnReconnect: false,
  })
}

/** The Starter skills of every Project and the global ones, as cdeck saved them. */
export function useStarterSkills() {
  return useQuery({
    queryKey: STARTER_SKILLS_KEY,
    queryFn: () => apiGet<StarterSkill[]>('/starter-skills'),
  })
}

export function useSetStarterSkill() {
  const queryClient = useQueryClient()
  return useMutation({
    mutationFn: (body: StarterSkillSet) => apiPut<void>('/starter-skills', body),
    onSuccess: () => queryClient.invalidateQueries({ queryKey: STARTER_SKILLS_KEY }),
  })
}

/** Sets the global Default model, or with null clears it. The pickers' Default labels follow. */
export function useSetDefaultModel() {
  const queryClient = useQueryClient()
  return useMutation({
    mutationFn: (model: string | null) =>
      apiPut<void>('/default-model', { model } satisfies DefaultModelSet),
    onSuccess: () => queryClient.invalidateQueries({ queryKey: MODELS_KEY }),
  })
}
