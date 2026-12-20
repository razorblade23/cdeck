import { useMutation, useQuery, useQueryClient, type QueryClient } from '@tanstack/react-query'
import { apiDelete, apiGet, apiPost, apiPut } from '../api/client'
import type { components } from '../api/schema'
import { MODELS_KEY } from '../tasks/api'
import { SHEET_KEY } from '../workflows/api'
import { FILE_KEY } from '../workflows/fileRequests'

export type Skill = components['schemas']['SkillRead']
export type StarterSkill = components['schemas']['StarterSkillRead']
export type StarterSkillSet = components['schemas']['StarterSkillSet']
export type DefaultModelSet = components['schemas']['DefaultModelSet']

export type Backend = components['schemas']['BackendRead']
export type BackendWrite = components['schemas']['BackendWrite']
export type Backends = components['schemas']['BackendsRead']

export const BACKENDS_KEY = ['backends']
// The Workflows page shows a file as invalid or valid by the Backends set, so it is read again.
const WORKFLOWS_KEYS = [['workflows'], ['tasks'], ['projects'], [FILE_KEY], [SHEET_KEY]]

export const SKILL_LISTING_KEY = 'skill-listing'
const STARTER_SKILLS_KEY = ['starter-skills']

/**
 * The skills the Agent of this key lists: the global ones, or with a Project's id those listed
 * only in its directory. They are listed when this appears, which runs the Agent, so never again
 * by itself, and not kept once it is gone.
 */
export function useSkillListing(projectId: number | null, agent: string) {
  return useQuery(skillListingOptions(useQueryClient(), projectId, agent))
}

/** The query behind {@link useSkillListing}, for a caller that asks for several at once. */
export function skillListingOptions(
  queryClient: QueryClient,
  projectId: number | null,
  agent: string,
) {
  return {
    queryKey: [SKILL_LISTING_KEY, agent, projectId],
    queryFn: async () => {
      try {
        // A POST, as it runs the Agent and can change what cdeck saves.
        const path = projectId === null ? '/skills' : `/projects/${projectId}/skills`
        return await apiPost<Skill[]>(`${path}?agent=${encodeURIComponent(agent)}`, undefined)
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
    refetchInterval: false as const,
    refetchOnWindowFocus: false,
    refetchOnReconnect: false,
  }
}

/** The Starter skills of every Agent, Project and the global ones, as cdeck saved them. */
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

/** Sets one Agent's Default model, or with null clears it. The pickers' Default labels follow. */
export function useSetDefaultModel() {
  const queryClient = useQueryClient()
  return useMutation({
    mutationFn: (body: DefaultModelSet) => apiPut<void>('/default-model', body),
    onSuccess: () => queryClient.invalidateQueries({ queryKey: MODELS_KEY }),
  })
}

/** The Backends set in cdeck's settings, and the cap on local Attempts. */
export function useBackends() {
  return useQuery({
    queryKey: BACKENDS_KEY,
    queryFn: () => apiGet<Backends>('/backends'),
  })
}

function useChangedBackends<T>(mutationFn: (variables: T) => Promise<unknown>) {
  const queryClient = useQueryClient()
  return useMutation({
    mutationFn,
    onSuccess: () =>
      Promise.all(
        [BACKENDS_KEY, ...WORKFLOWS_KEYS].map((queryKey) =>
          queryClient.invalidateQueries({ queryKey }),
        ),
      ),
  })
}

export const useAddBackend = () =>
  useChangedBackends((body: BackendWrite) => apiPost<Backend>('/backends', body))

/** Replaces the Backend called `name`, which the body may rename. */
export const useEditBackend = () =>
  useChangedBackends((v: { name: string; body: BackendWrite }) =>
    apiPut<Backend>(`/backends/${encodeURIComponent(v.name)}`, v.body),
  )

export type Kind = components['schemas']['KindRead']
export const KINDS_KEY = ['kinds']

/** Every Kind, the built-in ones first (ADR-0061). */
export function useKinds() {
  return useQuery({
    queryKey: KINDS_KEY,
    queryFn: () => apiGet<Kind[]>('/kinds'),
  })
}

function useChangedKinds<T>(mutationFn: (variables: T) => Promise<unknown>) {
  const queryClient = useQueryClient()
  return useMutation({
    mutationFn,
    onSuccess: () => queryClient.invalidateQueries({ queryKey: KINDS_KEY }),
  })
}

export const useAddKind = () =>
  useChangedKinds((body: components['schemas']['KindAdd']) => apiPost<Kind>('/kinds', body))

/** Replaces the description of the Kind called `name`; its name stays. */
export const useEditKind = () =>
  useChangedKinds((v: { name: string; description: string }) =>
    apiPut<Kind>(`/kinds/${encodeURIComponent(v.name)}`, { description: v.description }),
  )

export const useRemoveKind = () =>
  useChangedKinds((name: string) => apiDelete(`/kinds/${encodeURIComponent(name)}`))

export const useRemoveBackend = () =>
  useChangedBackends((name: string) => apiDelete(`/backends/${encodeURIComponent(name)}`))

export const useSetLocalCap = () =>
  useChangedBackends((cap: number) => apiPut<void>('/backends/local-cap', { cap }))

/** Makes Activity lines on a Backend, or with null turns them Off. */
export const useSetActivityBackend = () =>
  useChangedBackends((backend: string | null) =>
    apiPut<void>('/backends/activity-lines', { backend }),
  )
