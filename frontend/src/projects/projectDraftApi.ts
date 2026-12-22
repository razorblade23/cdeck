import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { apiDelete, apiGet, ApiError } from '../api/client'
import { readDraftAndSummary, type ProjectDraft, type ProjectDraftSummary } from './projectDraft'

export const PROJECT_DRAFTS_KEY = ['project-drafts']

/** The Project Drafts waiting to be looked over. */
export function useProjectDrafts() {
  return useQuery({
    queryKey: PROJECT_DRAFTS_KEY,
    queryFn: () => apiGet<ProjectDraft[]>('/project-drafts'),
  })
}

/** The Project's Draft with its summary, read from the server; null where it has none. */
export const readProjectDraft = (projectId: number) =>
  readDraftAndSummary(
    () => apiGet<ProjectDraft>(`/project-drafts/${projectId}`),
    () => apiGet<ProjectDraftSummary>(`/project-drafts/${projectId}/summary`),
  )

/**
 * As {@link readProjectDraft}, for the Draft listed with `createdAt`: a newer one is read anew,
 * never in place of this one.
 */
export function useProjectDraftRead(projectId: number, createdAt: string | undefined) {
  return useQuery({
    queryKey: [...PROJECT_DRAFTS_KEY, projectId, createdAt],
    queryFn: () => readProjectDraft(projectId),
    enabled: createdAt !== undefined,
  })
}

/**
 * Discard the Draft of `submitted`, its `created_at`: a newer one is kept (`draft_replaced`).
 */
export const discardProjectDraft = (projectId: number, submitted: string) =>
  apiDelete(`/project-drafts/${projectId}?submitted=${encodeURIComponent(submitted)}`)

export function useDiscardProjectDraft(projectId: number) {
  const queryClient = useQueryClient()
  return useMutation({
    mutationFn: async (submitted: string) => {
      try {
        await discardProjectDraft(projectId, submitted)
      } catch (failure) {
        // Discarded meanwhile, as in another tab.
        if (!(failure instanceof ApiError && failure.reason === 'no_project_draft')) throw failure
      }
    },
    onSettled: () => queryClient.invalidateQueries({ queryKey: PROJECT_DRAFTS_KEY }),
  })
}
