import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { apiGet, apiPatch, apiPost } from '../api/client'
import type { components } from '../api/schema'

export type Project = components['schemas']['ProjectRead']
export type ProjectCreate = components['schemas']['ProjectCreate']
export type ProjectUpdate = components['schemas']['ProjectUpdate']

const PROJECTS_KEY = ['projects']

export function useProjects() {
  return useQuery({ queryKey: PROJECTS_KEY, queryFn: () => apiGet<Project[]>('/projects') })
}

export function useArchivedProjects() {
  return useQuery({
    queryKey: [...PROJECTS_KEY, 'archived'],
    queryFn: () => apiGet<Project[]>('/projects?archived=true'),
  })
}

/** Archive or unarchive; both lists change either way (the key prefix covers both). */
export function useSetArchived(id: number) {
  const queryClient = useQueryClient()
  return useMutation({
    mutationFn: (archived: boolean) =>
      apiPost<Project>(`/projects/${id}/${archived ? 'archive' : 'unarchive'}`, undefined),
    onSuccess: () => queryClient.invalidateQueries({ queryKey: PROJECTS_KEY }),
  })
}

export function useCreateProject() {
  const queryClient = useQueryClient()
  return useMutation({
    mutationFn: (body: ProjectCreate) => apiPost<Project>('/projects', body),
    onSuccess: () => queryClient.invalidateQueries({ queryKey: PROJECTS_KEY }),
  })
}

export function useUpdateProject(id: number) {
  const queryClient = useQueryClient()
  return useMutation({
    mutationFn: (body: ProjectUpdate) => apiPatch<Project>(`/projects/${id}`, body),
    // A repo change alters the board too: its Linked Tasks become Local Tasks.
    onSuccess: () =>
      Promise.all(
        [PROJECTS_KEY, ['board']].map((queryKey) => queryClient.invalidateQueries({ queryKey })),
      ),
  })
}
