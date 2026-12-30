import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { apiGet, apiPatch, apiPost } from '../api/client'
import type { components } from '../api/schema'

export type Idea = components['schemas']['IdeaRead']
export type IdeaCreate = components['schemas']['IdeaCreate']
export type IdeaUpdate = components['schemas']['IdeaUpdate']

/** 'all' = every open Idea, 'none' = Ideas without a Project, a number = that Project. */
export type InboxFilter = 'all' | 'none' | number

const IDEAS_KEY = ['ideas']

export function useInbox(filter: InboxFilter) {
  const params =
    filter === 'all' ? '' : filter === 'none' ? '?no_project=true' : `?project_id=${filter}`
  return useQuery({
    queryKey: [...IDEAS_KEY, filter],
    queryFn: () => apiGet<Idea[]>(`/ideas${params}`),
  })
}

/** Ideas change the Inbox and every board's open-Idea badge. */
function useRefreshIdeas() {
  const queryClient = useQueryClient()
  return () =>
    Promise.all([
      queryClient.invalidateQueries({ queryKey: IDEAS_KEY }),
      queryClient.invalidateQueries({ queryKey: ['board'] }),
    ])
}

export function useCaptureIdea() {
  const refresh = useRefreshIdeas()
  return useMutation({
    mutationFn: (body: IdeaCreate) => apiPost<Idea>('/ideas', body),
    // Sent while the browser reports itself offline too: cdeck may well be reachable, and a
    // paused save would show neither an answer nor a reason.
    networkMode: 'always',
    onSuccess: refresh,
  })
}

export function useUpdateIdea(id: number) {
  const refresh = useRefreshIdeas()
  return useMutation({
    mutationFn: (body: IdeaUpdate) => apiPatch<Idea>(`/ideas/${id}`, body),
    onSuccess: refresh,
  })
}

export function useDropIdea(id: number) {
  const refresh = useRefreshIdeas()
  return useMutation({
    mutationFn: () => apiPost<Idea>(`/ideas/${id}/drop`, {}),
    onSuccess: refresh,
  })
}

export type IdeaPromote = components['schemas']['IdeaPromote']
export type PromoteResult = components['schemas']['PromoteResult']

/** Promoting creates Tasks too, so every board is refreshed along with the Inbox. */
export function usePromoteIdea(id: number) {
  const refresh = useRefreshIdeas()
  return useMutation({
    mutationFn: (body: IdeaPromote) => apiPost<PromoteResult>(`/ideas/${id}/promote`, body),
    onSuccess: refresh,
  })
}
