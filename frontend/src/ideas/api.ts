import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { apiGet, apiPatch, apiPost } from '../api/client'
import type { components } from '../api/schema'
import { saveIdea } from '../tasks/savedAnswers'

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

/** A save unanswered this long counts as failed, as quick capture can't be closed before. */
const CAPTURE_TIMEOUT_SECONDS = 15

export function useCaptureIdea() {
  const queryClient = useQueryClient()
  return useMutation({
    mutationFn: (body: IdeaCreate) =>
      apiPost<Idea>('/ideas', body, AbortSignal.timeout(CAPTURE_TIMEOUT_SECONDS * 1000)),
    // Sent while the browser reports itself offline too: cdeck may well be reachable, and a
    // paused save would show neither an answer nor a reason.
    networkMode: 'always',
    onSuccess: (idea) => saveIdea(queryClient, idea),
  })
}

export function useUpdateIdea(id: number) {
  const queryClient = useQueryClient()
  return useMutation({
    mutationFn: (body: IdeaUpdate) => apiPatch<Idea>(`/ideas/${id}`, body),
    onSuccess: (idea) => saveIdea(queryClient, idea),
  })
}

export function useDropIdea(id: number) {
  const queryClient = useQueryClient()
  return useMutation({
    mutationFn: () => apiPost<Idea>(`/ideas/${id}/drop`, {}),
    onSuccess: (idea) => saveIdea(queryClient, idea),
  })
}

export type IdeaPromote = components['schemas']['IdeaPromote']
export type PromoteResult = components['schemas']['PromoteResult']

/** Promoting creates Tasks too, which go onto the boards. */
export function usePromoteIdea(id: number) {
  const queryClient = useQueryClient()
  return useMutation({
    mutationFn: (body: IdeaPromote) => apiPost<PromoteResult>(`/ideas/${id}/promote`, body),
    onSuccess: ({ idea, tasks }) => saveIdea(queryClient, idea, tasks),
  })
}
