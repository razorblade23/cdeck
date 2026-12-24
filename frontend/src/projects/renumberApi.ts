import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { apiGet, apiPost } from '../api/client'
import type { components } from '../api/schema'

type Preview = components['schemas']['RenumberPreview']
type Done = components['schemas']['RenumberDone']

export function useRenumber(projectId: number) {
  const queryClient = useQueryClient()
  return useMutation({
    mutationFn: () => apiPost<Done>(`/projects/${projectId}/renumber`, undefined),
    // Task numbers are in nearly everything read, and nothing read before may be shown again.
    onSuccess: () => void queryClient.invalidateQueries(),
  })
}

/**
 * What Renumber would change, read as the dialog opens and as things change while it is open. Not
 * read while `paused`: a Renumber under way would make it answer of the numbers already changed.
 */
export function useRenumberPreview(projectId: number, paused: boolean) {
  return useQuery({
    queryKey: ['projects', projectId, 'renumber'],
    queryFn: () => apiGet<Preview>(`/projects/${projectId}/renumber`),
    enabled: !paused,
    staleTime: 0,
    gcTime: 0,
    retry: false,
  })
}
