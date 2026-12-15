import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { apiGet, apiPatch, apiPost } from '../api/client'
import type { components } from '../api/schema'
import { projectColourStyle } from './colour'

export type Project = components['schemas']['ProjectRead']
export type ProjectCreate = components['schemas']['ProjectCreate']
export type ProjectUpdate = components['schemas']['ProjectUpdate']

const PROJECTS_KEY = ['projects']

export function useProjects() {
  return useQuery({ queryKey: PROJECTS_KEY, queryFn: () => apiGet<Project[]>('/projects') })
}

/** The GitHub repo (`owner/name`) of a Project, for markdown references; undefined without one. */
export function useProjectRepo(projectId: number): string | undefined {
  return useProjects().data?.find((p) => p.id === projectId)?.github_repo ?? undefined
}

/**
 * The style that marks an element as a Project's, for a caller that has only its id. While the
 * Projects load it is transparent, so that a wrong colour never flashes; with no such Project, or
 * none loaded, it is the automatic colour.
 */
export function useProjectColourStyle(projectId: number) {
  const projects = useProjects()
  if (projects.isPending) return { '--project-colour': 'transparent' }
  const project = projects.data?.find((p) => p.id === projectId)
  return projectColourStyle(project ?? { id: projectId, colour: null })
}

export function useArchivedProjects() {
  return useQuery({
    queryKey: [...PROJECTS_KEY, 'archived'],
    queryFn: () => apiGet<Project[]>('/projects?archived=true'),
  })
}

/** Whether the Project's Parallel Sessions switch can be turned on, which the server asks git. */
export function useParallelSessionsAvailability(id: number) {
  return useQuery({
    queryKey: [...PROJECTS_KEY, id, 'parallel-sessions'],
    queryFn: () =>
      apiGet<components['schemas']['ParallelSessionsRead']>(`/projects/${id}/parallel-sessions`),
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
